"""Domain models and request bodies."""

import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Role = Literal["user", "assistant"]
# streaming: placeholder while the model runs. cancelled: the user pressed Stop
# (partial text kept). error: the provider or pipeline failed. interrupted: the
# server lost track of the generation (process restart) before it finished.
MessageStatus = Literal["complete", "streaming", "cancelled", "error", "interrupted"]
ReasoningEffort = Literal["low", "medium", "high"]


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_id() -> str:
    return str(uuid.uuid4())


class Usage(BaseModel):
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None


class Timing(BaseModel):
    """Measured by the worker, in milliseconds."""
    queue_ms: int | None = None        # job enqueued -> worker picked it up
    ttft_ms: int | None = None         # provider request sent -> first answer text
    total_ms: int | None = None        # provider request sent -> stream finished


class ContextInfo(BaseModel):
    """What the model was shown when it wrote this reply."""
    included_messages: int
    omitted_messages: int
    estimated_tokens: int
    first_message_id: str | None = None


class MessageError(BaseModel):
    code: str
    message: str
    retryable: bool = True


class Message(BaseModel):
    id: str = Field(default_factory=new_id)
    role: Role
    content: str = ""
    created_at: str = Field(default_factory=now_iso)
    status: MessageStatus = "complete"
    client_message_id: str | None = None
    generation_id: str | None = None
    model: str | None = None
    finish_reason: str | None = None
    usage: Usage | None = None
    timing: Timing | None = None
    context: ContextInfo | None = None
    error: MessageError | None = None
    edited: bool = False


class Conversation(BaseModel):
    id: str = Field(default_factory=new_id)
    user_id: str
    title: str = "New conversation"
    title_source: Literal["auto", "user", "none"] = "none"
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)
    messages: list[Message] = Field(default_factory=list)


class ConversationSummary(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int
    snippet: str | None = None


class Preferences(BaseModel):
    reasoning_effort: ReasoningEffort = "low"
    custom_instructions: str = Field("", max_length=1000)


class User(BaseModel):
    id: str = Field(default_factory=new_id)
    name: str
    created_at: str = Field(default_factory=now_iso)
    preferences: Preferences = Field(default_factory=Preferences)


# ---- Request bodies ---------------------------------------------------------

def _clean_name(value: str) -> str:
    value = " ".join(value.split())
    if not value:
        raise ValueError("Enter a name.")
    return value


class CreateSessionBody(BaseModel):
    name: str = Field(..., max_length=60)

    _name = field_validator("name")(_clean_name)


class PreferencesPatch(BaseModel):
    reasoning_effort: ReasoningEffort | None = None
    custom_instructions: str | None = Field(None, max_length=1000)


class UpdateMeBody(BaseModel):
    name: str | None = Field(None, max_length=60)
    preferences: PreferencesPatch | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return None if value is None else _clean_name(value)


class RenameBody(BaseModel):
    title: str = Field(..., max_length=120)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Enter a title.")
        return value


class SendMessageBody(BaseModel):
    # Length is checked against settings in the service so the limit stays configurable.
    content: str
    client_message_id: str | None = Field(None, pattern=r"^[A-Za-z0-9-]{8,64}$")


class EditMessageBody(BaseModel):
    content: str
