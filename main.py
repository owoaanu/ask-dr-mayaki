import datetime
import os
from fastapi import FastAPI, HTTPException, BackgroundTasks, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import requests
from sqlalchemy import create_engine, Column, Integer, String, Date
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session

from dotenv import load_dotenv

# Load the variables from the .env file
load_dotenv()

app = FastAPI(title="GFG Online Anonymous Router")

# 1. CORS Setup for Hostinger Website Builder Integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["POST"],
    allow_headers=["*"],
)

# 2. Extract Secrets from Environment Variables
# Pxxl provides a connection string. Make sure it starts with "postgresql://"
DATABASE_URL = os.getenv("DATABASE_URL") 
GREEN_API_URL = os.getenv("GREEN_API_URL")
DESTINATION_CHAT_ID = os.getenv("DESTINATION_CHAT_ID")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL environment variable is missing.")

if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

# 3. PostgreSQL Database Setup via SQLAlchemy
engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

class DailyCounter(Base):
    __tablename__ = "daily_counters"
    id = Column(Integer, primary_key=True, index=True)
    question = Column(String, nullable=False)
    date = Column(Date, unique=True, index=True, nullable=False)
    count = Column(Integer, default=0, nullable=False)

# Instantly provisions the counters table if it doesn't exist yet
Base.metadata.create_all(bind=engine)

class QuestionRequest(BaseModel):
    question: str

# Dependency to yield transactional DB sessions
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# 4. Atomically Track Sequences in Postgres
def get_and_increment_sequence(db: Session, question:str, today: datetime.date) -> int:
    record = db.query(DailyCounter).filter(DailyCounter.date == today).first()
    if not record:
        record = DailyCounter(date=today, question=question, count=1)
        db.add(record)
    else:
        record.count += 1
    db.commit()
    db.refresh(record)
    return record.count

# 5. Outbound Network Dispatcher
def dispatch_to_green_api(formatted_text: str):
    if not GREEN_API_URL or not DESTINATION_CHAT_ID:
        print("Configuration Error: API parameters are missing.")
        return

    payload = {
        "chatId": DESTINATION_CHAT_ID,
        "message": formatted_text,
        "linkPreview": False,
        # "customPreview": {}
    }
    headers = {'Content-Type': 'application/json'}

    try:
        response = requests.post(GREEN_API_URL, json=payload, headers=headers, timeout=12)
        print(f"Green API Response Status: {response.status_code}")
        print(f"Green API Response Headers: {response.text}")
    except requests.RequestException as e:
        print(f"Network error dispatching payload: {e}")

# 6. Primary Inbound Endpoint called by Hostinger
@app.post("/api/v1/messages")
async def receive_anonymous_question(
    payload: QuestionRequest, 
    background_tasks: BackgroundTasks, 
    db: Session = Depends(get_db)
):
    if not payload.question.strip():
        raise HTTPException(status_code=400, detail="Payload string cannot be empty.")

    today = datetime.date.today()
    msg_sequence = get_and_increment_sequence(db, payload.question.strip(), today)

    # Beautiful bold structural markdown
    formatted_message = (
        f"*New Question from GFG Website*\n"
        f"*Date:* {today.strftime('%Y-%m-%d')} (Msg #{msg_sequence})\n\n"
        f"{payload.question.strip()}"
    )

    # Execute downstream WhatsApp task in the background 
    background_tasks.add_task(dispatch_to_green_api, formatted_message)

    return {"status": "success", "sequence": msg_sequence}

@app.get("/")
def health_check():
    return {"status": "healthy", "engine": "PostgreSQL Operational"}