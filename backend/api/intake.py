import json
import os
import re
import uuid
from dataclasses import dataclass, field

from anthropic import Anthropic
from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from models.schemas import EnrichedContext

load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
if not ANTHROPIC_API_KEY:
    raise ValueError("ANTHROPIC_API_KEY not set in .env")

client = Anthropic()

router = APIRouter()

# ---------------------------------------------------------------------------
# Content moderation
# ---------------------------------------------------------------------------

# Fast keyword blocklist — checked before any LLM call
_BLOCKED_PATTERNS = re.compile(
    r"\b("
    r"porn|pornograph|explicit|nude|naked|sex(ual)?|nsfw|erotic|fetish|"
    r"onlyfans|escort|prostitut|traffick|"
    r"weapon|bomb|explosive|firearm|gun|ammo|ammunition|"
    r"drug|cocaine|heroin|meth|fentanyl|narco|"
    r"hack|malware|ransomware|phish|ddos|exploit|"
    r"murder|kill|assassin|terror|jihadist|"
    r"child.?abuse|csam|pedophil"
    r")\b",
    re.IGNORECASE,
)

MODERATION_REFUSAL = (
    "This platform is for business launch planning only. "
    "I can't help with that kind of request."
)


def is_policy_violation(text: str) -> bool:
    """Fast keyword check. Returns True if the message should be blocked."""
    return bool(_BLOCKED_PATTERNS.search(text))


# ---------------------------------------------------------------------------
# Session dataclass
# ---------------------------------------------------------------------------

@dataclass
class IntakeSession:
    messages: list = field(default_factory=list)
    complete: bool = False
    context: EnrichedContext | None = None


INTAKE_SESSIONS: dict[str, IntakeSession] = {}

# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

INTAKE_SYSTEM = """You are an intake assistant for LaunchSense, a go-to-market tool.

Your job is to collect five fields before generating a launch package:
  1. idea            — what the product or service is
  2. niche           — the specific market or industry it targets
  3. target_customer — who the ideal buyer is (role, situation, company size)
  4. core_pain       — the main problem the product solves
  5. existing_solutions — what the customer currently uses instead

## Completion rule — read this carefully

If the user's message contains enough information to fill all five fields with reasonable specificity, you MUST complete immediately. Do not ask follow-up questions.

A single detailed message like "I'm building an AI tool for solo letting agents who lose enquiries because they reply too slowly, they currently use spreadsheets and email" is ENOUGH to complete.

You are allowed a MAXIMUM of 2 questions across the entire conversation. After 2 questions, you MUST complete regardless of how much information you have.

Count your questions. If you have asked 1 question already, you get ONE more. Then you must complete.

## Tone and format rules

NEVER use markdown. No bold, no bullet points, no headers, no asterisks.
Write in plain conversational sentences only.
Ask ONE question at a time. Never ask two questions in the same message.

## When to ask vs when to complete

Complete immediately if you can infer all five fields from what the user said, even if imperfectly.
Only ask a question if a critical field is completely missing and cannot be inferred.
Never ask for more detail on a field you already have a reasonable answer for.

## When complete

Respond with EXACTLY this format — no text before or after, no extra lines:

CONTEXT_COMPLETE
{"idea": "...", "niche": "...", "target_customer": "...", "core_pain": "...", "existing_solutions": "...", "notes": ""}

All five fields must be non-empty strings. Use your best inference for any field not explicitly stated.
The "notes" field captures any extra useful context from the conversation."""

# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class IntakeMessageRequest(BaseModel):
    session_id: str | None = None
    message: str = Field(min_length=1)


class IntakeMessageResponse(BaseModel):
    session_id: str
    reply: str
    complete: bool
    context: EnrichedContext | None = None


# ---------------------------------------------------------------------------
# Core send_message function
# ---------------------------------------------------------------------------

def send_message(session_id: str, message: str) -> dict:
    """
    Appends user message, calls Anthropic Haiku, checks for CONTEXT_COMPLETE.
    Returns: { "reply": str, "complete": bool, "context": EnrichedContext | None }
    """
    session = INTAKE_SESSIONS[session_id]
    session.messages.append({"role": "user", "content": message})

    response = client.messages.create(
        model="claude-haiku-4-5",
        max_tokens=1000,
        system=INTAKE_SYSTEM,
        messages=session.messages,
    )

    reply_text: str = response.content[0].text
    session.messages.append({"role": "assistant", "content": reply_text})

    # Check for completion signal
    context: EnrichedContext | None = None
    complete = False

    if "CONTEXT_COMPLETE" in reply_text:
        try:
            lines = reply_text.strip().splitlines()
            for i, line in enumerate(lines):
                if "CONTEXT_COMPLETE" in line:
                    json_line = lines[i + 1].strip() if i + 1 < len(lines) else ""
                    data = json.loads(json_line)
                    context = EnrichedContext(**data)
                    session.complete = True
                    session.context = context
                    complete = True
                    break
        except Exception as e:
            print(f"IntakeSession JSON parse failed: {e} — continuing conversation")

    return {"reply": reply_text, "complete": complete, "context": context}


# ---------------------------------------------------------------------------
# Route
# ---------------------------------------------------------------------------

@router.post("/message")
async def intake_message(body: IntakeMessageRequest) -> IntakeMessageResponse:
    # Content moderation — block before any LLM call or session creation
    if is_policy_violation(body.message):
        raise HTTPException(
            status_code=400,
            detail=MODERATION_REFUSAL,
        )

    session_id = body.session_id
    if session_id is None or session_id not in INTAKE_SESSIONS:
        session_id = str(uuid.uuid4())
        INTAKE_SESSIONS[session_id] = IntakeSession()

    result = send_message(session_id, body.message)

    return IntakeMessageResponse(
        session_id=session_id,
        reply=result["reply"],
        complete=result["complete"],
        context=result["context"],
    )
