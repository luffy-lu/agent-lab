from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

app = FastAPI(title="agent-lab")

class EchoRequest(BaseModel):
    text: str

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/echo")
def echo(req: EchoRequest):
    return {"echo": req.text}

# app.mount("/static", StaticFiles(directory="static"), name="static")  # 建好 static 目录再加