import os, re, uuid, time, zipfile, io, logging
from pathlib import Path
from typing import List, Dict, Optional

import requests
from fastapi import FastAPI, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

APP_NAME = "NAGENDRA AI BUILDER"
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
MAX_UPLOAD_BYTES = 1_500_000

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(APP_NAME)

PROVIDERS = {
    "addy_chatgpt": ("Addy ChatGPT", "https://addy-chatgpt-api.vercel.app/", "text"),
    "gemini_proxy": ("Gemini Proxy", "https://gemini-api-flame.vercel.app/", "q"),
    "freegpt": ("FreeGPT", "https://free-unoficial-gpt4o-mini-api-g70n.onrender.com/chat/", "query"),
}
ORDER = ["addy_chatgpt", "gemini_proxy", "freegpt", "gemini_official"]
SESSIONS: Dict[str, dict] = {}
RATE: Dict[str, list] = {}

SYSTEM_PROMPT = """You are NAGENDRA AI BUILDER, a practical coding assistant. Give complete, usable solutions rather than tiny snippets. When asked to create or modify a project, output every required file in full in separate fenced code blocks. Each code fence must include a relative filename, exactly like: ```python filename=main.py or ```html filename=static/index.html. Include setup instructions. Never claim a file was created, hosted, tested, or deployed unless that actually happened. Never ask for passwords, bot tokens, or private API keys. Do not execute generated code."""

FIX_PROMPT = """You are a careful full-file code repair assistant. The user uploaded an existing source file and asked you to improve/fix it.
Read the entire supplied file. Diagnose the actual issue based on the source and the user's instruction.
Return the COMPLETE corrected replacement file, not a snippet, not a diff, and do not omit unchanged sections.
Preserve existing features and behavior unless the user explicitly asks to remove them.
Do not invent successful tests. Include the complete replacement in exactly one fenced code block with filename=THE_ORIGINAL_FILENAME, e.g. ```python filename=bot.py.
After that, briefly explain what you changed and any setup steps. Do not execute the uploaded code."""

app = FastAPI(title=APP_NAME)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=12000)
    history: List[dict] = Field(default_factory=list)
    session_id: Optional[str] = None
    build_mode: bool = False

class ChatResponse(BaseModel):
    answer: str
    provider: str
    session_id: str
    download_url: Optional[str] = None
    files: List[str] = []

def extract_text(data):
    if isinstance(data, str):
        return data.strip()
    if isinstance(data, dict):
        for key in ("response", "message", "reply", "answer", "text", "result", "content"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        try:
            return data["choices"][0]["message"]["content"].strip()
        except Exception:
            return ""
    return ""

def call_provider(key, prompt):
    if key in PROVIDERS:
        _, endpoint, param = PROVIDERS[key]
        try:
            response = requests.get(endpoint, params={param: prompt}, timeout=(8, 45),
                headers={"User-Agent": "NAGENDRA-AI-BUILDER/1.2"})
            if response.status_code == 200:
                try:
                    return extract_text(response.json())
                except ValueError:
                    log.warning("%s returned non-JSON", key)
        except requests.RequestException as exc:
            log.info("%s unavailable: %s", key, str(exc)[:150])
    elif key == "gemini_official" and GEMINI_API_KEY:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
            response = requests.post(url, params={"key": GEMINI_API_KEY},
                json={"contents":[{"role":"user","parts":[{"text":prompt}]}],
                      "generationConfig":{"temperature":0.3,"maxOutputTokens":8192}},
                timeout=(8,60))
            if response.status_code == 200:
                data=response.json()
                return data.get("candidates",[{}])[0].get("content",{}).get("parts",[{}])[0].get("text","").strip()
            log.warning("Gemini HTTP %s",response.status_code)
        except requests.RequestException as exc:
            log.info("Gemini unavailable: %s",str(exc)[:150])
    return None

def ask_ai(prompt):
    for key in ORDER:
        answer=call_provider(key,prompt)
        if answer and len(answer.strip())>1:
            return answer,key
    raise HTTPException(503,"All AI providers are unavailable. Please try again later or configure GEMINI_API_KEY in hosting environment.")

def parse_files(answer):
    pattern=re.compile(r"```([\w.+-]*)\s+filename=([^\s`]+)\s*\n(.*?)```",re.S|re.I)
    files=[]
    for _lang,name,body in pattern.findall(answer):
        name=name.replace("\\","/").lstrip("/")
        parts=[p for p in name.split("/") if p not in ("",".","..")]
        if parts and body.strip() and len(body)<2_000_000:
            files.append(("/".join(parts),body.rstrip()+"\n"))
    return files

def save_zip(files):
    session_id=str(uuid.uuid4())
    SESSIONS[session_id]={"created":time.time(),"files":files}
    return session_id, f"/api/download/{session_id}"

def enforce_rate(ip):
    now=time.time()
    hits=[stamp for stamp in RATE.get(ip,[]) if now-stamp<60]
    if len(hits)>=12:
        raise HTTPException(429,"Too many requests. Wait one minute.")
    hits.append(now);RATE[ip]=hits

@app.get("/",response_class=HTMLResponse)
def home():
    return (STATIC_DIR/"index.html").read_text(encoding="utf-8")

@app.get("/api/health")
def health():
    return {"ok":True,"name":APP_NAME,"gemini_key_configured":bool(GEMINI_API_KEY),
            "providers":list(PROVIDERS.keys())+(["gemini_official"] if GEMINI_API_KEY else [])}

@app.post("/api/chat",response_model=ChatResponse)
def chat(body:ChatRequest,request:Request):
    enforce_rate(request.client.host if request.client else "unknown")
    rows=[]
    for item in body.history[-8:]:
        role="Assistant" if item.get("role")=="assistant" else "User"
        rows.append(f"{role}: {str(item.get('content',''))[:3500]}")
    prompt=SYSTEM_PROMPT+"\n\n"+"\n".join(rows)+f"\nUser: {body.message}"
    if body.build_mode:
        prompt+="\n\nFULL PROJECT FILE MODE: Return every required file in full. Use fenced blocks with filename=relative/path."
    answer,provider=ask_ai(prompt)
    session_id=body.session_id or str(uuid.uuid4())
    files=parse_files(answer);download_url=None
    if files:
        session_id,download_url=save_zip(files)
    return ChatResponse(answer=answer,provider=provider,session_id=session_id,
                        download_url=download_url,files=[n for n,_ in files])

@app.post("/api/fix-file",response_model=ChatResponse)
async def fix_file(request:Request,file:UploadFile=File(...),instruction:str=Form(...)):
    enforce_rate(request.client.host if request.client else "unknown")
    filename=Path(file.filename or "uploaded_file.txt").name
    allowed={".py",".html",".htm",".css",".js",".json",".txt",".md",".xml",".yml",".yaml",
             ".java",".kt",".dart",".php",".sql",".sh",".zip"}
    if Path(filename).suffix.lower() not in allowed:
        raise HTTPException(415,"This file type is not supported. Upload a text/code file such as .py, .html, .js, .json or .txt.")
    content=await file.read(MAX_UPLOAD_BYTES+1)
    if len(content)>MAX_UPLOAD_BYTES:
        raise HTTPException(413,"File is too large. Maximum upload size is 1.5 MB.")
    try:
        source=content.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(415,"This file is not UTF-8 text. Upload a normal source-code or text file, not a binary file or ZIP.")
    if not source.strip():
        raise HTTPException(400,"The uploaded file is empty.")
    prompt=(FIX_PROMPT+f"\n\nOriginal filename: {filename}\nUser instruction: {instruction[:5000]}"
            +f"\n\n----- BEGIN COMPLETE ORIGINAL FILE -----\n{source}\n----- END ORIGINAL FILE -----")
    answer,provider=ask_ai(prompt)
    files=parse_files(answer)
    # If model supplied a filename-less single code block, accept its full contents as the replacement.
    if not files:
        blocks=re.findall(r"```[^\n`]*\n(.*?)```",answer,re.S)
        if len(blocks)==1 and blocks[0].strip():
            files=[(filename,blocks[0].rstrip()+"\n")]
    if not files:
        raise HTTPException(502,"AI did not return a complete replacement file. Please retry with a clearer instruction.")
    # Force the download to retain the original uploaded filename.
    replacement=files[0][1]
    files=[(filename,replacement)]
    session_id,download_url=save_zip(files)
    explanation=re.sub(r"```[\s\S]*?```","[complete replacement file attached below as a download]",answer).strip()
    if not explanation:
        explanation="The complete corrected file is ready to download."
    explanation += "\n\n✅ Complete replacement file prepared: "+filename+"\n📦 Use the download button to get the full file ZIP."
    return ChatResponse(answer=explanation,provider=provider,session_id=session_id,
                        download_url=download_url,files=[filename])

@app.get("/api/download/{session_id}")
def download(session_id:str):
    item=SESSIONS.get(session_id)
    if not item or time.time()-item["created"]>3600:
        raise HTTPException(404,"Generated download expired after one hour. Upload the file again.")
    memory=io.BytesIO()
    with zipfile.ZipFile(memory,"w",zipfile.ZIP_DEFLATED) as archive:
        for name,content in item["files"]:
            archive.writestr(name,content)
    memory.seek(0)
    return StreamingResponse(memory,media_type="application/zip",
        headers={"Content-Disposition":"attachment; filename=nagendra_fixed_file.zip"})

if __name__=="__main__":
    import uvicorn
    uvicorn.run("main:app",host="0.0.0.0",port=int(os.getenv("PORT","8000")),reload=False)
