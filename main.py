import datetime
import os
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv

# Supabase Client and Official Meta API via pywa
from supabase import create_client, Client
from pywa import WhatsApp, errors, types

# Load the variables from the .env file
load_dotenv()

app = FastAPI(title="GFG Online Anonymous Router via Supabase")

# 1. CORS Setup for Hostinger Website Builder Integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["POST"],
    allow_headers=["*"],
)

# 2. Extract Infrastructure Secrets
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
DESTINATION_CHAT_ID = os.getenv("DESTINATION_CHAT_ID")
META_PHONE_NUMBER_ID = os.getenv("META_PHONE_NUMBER_ID")
META_PERMANENT_TOKEN = os.getenv("META_PERMANENT_TOKEN")
TEMPLATE_NAME = os.getenv("TEMPLATE_NAME", "anon_form_received")

if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError("Supabase credentials missing from environment configuration.")

if not META_PHONE_NUMBER_ID or not META_PERMANENT_TOKEN:
    raise RuntimeError("Meta WhatsApp API credentials missing from environment configuration.")

# Initialize Clients
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
wa = WhatsApp(phone_id=META_PHONE_NUMBER_ID, token=META_PERMANENT_TOKEN)

class QuestionRequest(BaseModel):
    question: str

# 3. Outbound Network Dispatcher via PyWa Client
def dispatch_to_whatsapp(formatted_text: str, raw_question: str):
    if not DESTINATION_CHAT_ID:
        print("Configuration Error: DESTINATION_CHAT_ID parameters are missing.")
        return

    try:
        # Route A: Try delivering free-form bold markdown message assuming CSW is active
        wa.send_message(to=DESTINATION_CHAT_ID, text=formatted_text)
        print("WhatsApp free-form text delivered successfully.")
        
    except errors.ReEngagementMessage:
        # Route B: Fallback triggered when the 24-hour Customer Service Window is closed
        print("Customer Service Window is closed. Falling back to Utility Template...")
        try:
            wa.send_template(
                to=DESTINATION_CHAT_ID,
                template=types.Template(
                    name=TEMPLATE_NAME,
                    language=types.Template.Language.ENGLISH,
                    body=[
                        types.Template.TextValue(value=raw_question)  # Maps to positional placeholder {{1}}
                    ]
                )
            )
            print("Fallback Template delivered successfully. CSW is now refreshed.")
        except errors.WhatsAppError as template_err:
            print(f"Meta template delivery failure: {template_err.message} (Code: {template_err.error_code})")
            
    except errors.WhatsAppError as e:
        print(f"Meta Base API Error: {e.message} (Code: {e.error_code}, Trace ID: {e.fbtrace_id})")

# 4. Primary Inbound Endpoint called by Hostinger Form Action
@app.post("/api/v1/messages")
async def receive_anonymous_question(payload: QuestionRequest, background_tasks: BackgroundTasks):
    raw_text = payload.question.strip()
    if not raw_text:
        raise HTTPException(status_code=400, detail="Payload string cannot be empty.")

    today_str = datetime.date.today().strftime('%Y-%m-%d')
    
    try:
        # Trigger the RPC function on Supabase. This updates the database and
        # locks concurrently executing requests automatically in the cloud.
        rpc_response = supabase.rpc(
            "get_and_increment_sequence", 
            {"p_question": raw_text, "p_date": today_str}
        ).execute()
        
        msg_sequence = rpc_response.data
    except Exception as db_err:
        print(f"Supabase RPC Exception: {db_err}")
        raise HTTPException(status_code=500, detail="Database processing failure.")

    # Clean formatting used for standard free-form window deliveries
    formatted_message = (
        f"*New Question from GFG Website*\n"
        f"*Date:* {today_str} (Msg #{msg_sequence})\n\n"
        f"{raw_text}"
    )

    # Hand off network call to FastAPI background threads to prevent web timeouts
    background_tasks.add_task(dispatch_to_whatsapp, formatted_message, raw_text)

    return {"status": "success", "sequence": msg_sequence}

@app.get("/")
def health_check():
    return {"status": "healthy", "engine": "Supabase Integration Layer Live"}