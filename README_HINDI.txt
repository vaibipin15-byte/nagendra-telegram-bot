NAGENDRA AI BUILDER — FILE FIX UPDATE

WHAT IS NEW:
- Upload an existing source file using the "Upload old file" button.
- Type the error or change you want.
- Press Send. The backend sends the full text file to the AI provider.
- The AI is instructed to return a complete replacement file, not a snippet.
- A ZIP download button appears when a replacement file is returned.
- The original filename is retained inside the downloaded ZIP.

DEPLOY:
1. Deploy this entire folder to a Python hosting service such as Render.
2. Do NOT deploy only static/index.html to Netlify. The Python backend must run.
3. The included render.yaml can be used as a Render Blueprint via a GitHub repository.
4. Install requirements.txt and run: uvicorn main:app --host 0.0.0.0 --port $PORT
5. Add GEMINI_API_KEY as a private environment variable for official Gemini access if available.

LIMITS AND SAFETY:
- Supports UTF-8 text/source files up to 1.5 MB. ZIP and binary uploads are not actually unpacked; upload the source file itself.
- Download ZIPs are temporary and expire after one hour.
- AI provider endpoints may be unavailable or may change. Live API testing was not performed.
- Never upload passwords, bot tokens, private keys, or personal data.
- Generated code is not executed by this website.
