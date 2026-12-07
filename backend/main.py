import hashlib
import os
import secrets
import uuid
from contextlib import contextmanager
from typing import Iterator

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, URL


DATABASE_URL = URL.create(
    drivername="postgresql+psycopg",
    username=os.environ["DB_USER"],
    password=os.environ["DB_PASSWORD"],
    host=os.environ.get("DB_HOST", "localhost"),
    port=int(os.environ.get("DB_PORT", "5432")),
    database=os.environ["DB_NAME"],
)
engine = create_engine(
    DATABASE_URL,
    connect_args={"connect_timeout": 5},
    pool_pre_ping=True,
)


@contextmanager
def database() -> Iterator[Connection]:
    with engine.begin() as connection:
        yield connection


def initialize_database() -> None:
    with database() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(1112292932)"))
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS rooms (
                    id TEXT PRIMARY KEY,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS questions (
                    id BIGSERIAL PRIMARY KEY,
                    room_id TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
                    position SMALLINT NOT NULL CHECK (position BETWEEN 0 AND 2),
                    text TEXT NOT NULL,
                    UNIQUE (room_id, position)
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS participants (
                    id BIGSERIAL PRIMARY KEY,
                    room_id TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    ready BOOLEAN NOT NULL DEFAULT FALSE,
                    joined_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS participants_room_id ON participants(room_id)")
        )
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS answers (
                    participant_id BIGINT NOT NULL REFERENCES participants(id) ON DELETE CASCADE,
                    question_id BIGINT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                    text TEXT NOT NULL,
                    PRIMARY KEY (participant_id, question_id)
                )
                """
            )
        )


initialize_database()

cors_allowed_origins = [
    origin.strip()
    for origin in os.environ.get("CORS_ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]

app = FastAPI(
    title="BlindAnswer API",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Content-Type", "X-Participant-Token"],
)


class CreateRoomRequest(BaseModel):
    questions: list[str] = Field(min_length=3, max_length=3)

    @field_validator("questions")
    @classmethod
    def validate_questions(cls, questions: list[str]) -> list[str]:
        cleaned = [question.strip() for question in questions]
        if any(not question for question in cleaned):
            raise ValueError("Har bir savolni to‘ldiring.")
        if any(len(question) > 300 for question in cleaned):
            raise ValueError("Savol 300 belgidan oshmasligi kerak.")
        return cleaned


class JoinRoomRequest(BaseModel):
    name: str = Field(min_length=1, max_length=50)

    @field_validator("name")
    @classmethod
    def validate_name(cls, name: str) -> str:
        cleaned = name.strip()
        if not cleaned:
            raise ValueError("Ismingizni kiriting.")
        return cleaned


class AnswersRequest(BaseModel):
    answers: list[str] = Field(min_length=3, max_length=3)

    @field_validator("answers")
    @classmethod
    def validate_answers(cls, answers: list[str]) -> list[str]:
        cleaned = [answer.strip() for answer in answers]
        if any(not answer for answer in cleaned):
            raise ValueError("Uchala savolga ham javob bering.")
        if any(len(answer) > 1000 for answer in cleaned):
            raise ValueError("Javob 1000 belgidan oshmasligi kerak.")
        return cleaned


def participant_for(
    connection: Connection,
    room_id: str,
    token: str | None,
    *,
    lock: bool = False,
) -> dict:
    if not token:
        raise HTTPException(status_code=401, detail="Ishtirokchi tokeni kerak.")
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    query = "SELECT * FROM participants WHERE room_id = :room_id AND token_hash = :token_hash"
    if lock:
        query += " FOR UPDATE"
    participant = (
        connection.execute(
            text(query),
            {"room_id": room_id, "token_hash": token_hash},
        )
        .mappings()
        .first()
    )
    if participant is None:
        raise HTTPException(status_code=401, detail="Ishtirokchi tokeni noto‘g‘ri.")
    return participant


def require_room(connection: Connection, room_id: str) -> None:
    room = connection.execute(
        text("SELECT 1 FROM rooms WHERE id = :room_id"),
        {"room_id": room_id},
    ).first()
    if room is None:
        raise HTTPException(status_code=404, detail="Xona topilmadi.")


@app.get("/api/health")
def health() -> dict[str, str]:
    with database() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.post("/api/rooms", status_code=201)
def create_room(request: CreateRoomRequest) -> dict[str, str]:
    room_id = uuid.uuid4().hex
    with database() as connection:
        connection.execute(
            text("INSERT INTO rooms (id) VALUES (:room_id)"),
            {"room_id": room_id},
        )
        connection.execute(
            text(
                """
                INSERT INTO questions (room_id, position, text)
                VALUES (:room_id, :position, :text)
                """
            ),
            [
                {"room_id": room_id, "position": position, "text": question}
                for position, question in enumerate(request.questions)
            ],
        )
    return {"room_id": room_id}


@app.post("/api/rooms/{room_id}/join", status_code=201)
def join_room(room_id: str, request: JoinRoomRequest) -> dict[str, str]:
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with database() as connection:
        room = connection.execute(
            text("SELECT id FROM rooms WHERE id = :room_id FOR UPDATE"),
            {"room_id": room_id},
        ).mappings().first()
        if room is None:
            raise HTTPException(status_code=404, detail="Xona topilmadi.")
        participant_count = connection.execute(
            text("SELECT COUNT(*) AS count FROM participants WHERE room_id = :room_id"),
            {"room_id": room_id},
        ).mappings().one()["count"]
        if participant_count >= 2:
            raise HTTPException(status_code=409, detail="Xona to‘la.")
        connection.execute(
            text(
                """
                INSERT INTO participants (room_id, name, token_hash)
                VALUES (:room_id, :name, :token_hash)
                """
            ),
            {"room_id": room_id, "name": request.name, "token_hash": token_hash},
        )
    return {"participant_token": token}


@app.get("/api/rooms/{room_id}/status")
def room_status(
    room_id: str,
    response: Response,
    participant_token: str | None = Header(default=None, alias="X-Participant-Token"),
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    with database() as connection:
        require_room(connection, room_id)
        participant = participant_for(connection, room_id, participant_token)
        questions = (
            connection.execute(
                text("SELECT id, text FROM questions WHERE room_id = :room_id ORDER BY position"),
                {"room_id": room_id},
            )
            .mappings()
            .all()
        )
        participants = (
            connection.execute(
                text(
                    "SELECT id, name, ready FROM participants "
                    "WHERE room_id = :room_id ORDER BY id"
                ),
                {"room_id": room_id},
            )
            .mappings()
            .all()
        )
        own_answers = (
            connection.execute(
                text("SELECT question_id, text FROM answers WHERE participant_id = :participant_id"),
                {"participant_id": participant["id"]},
            )
            .mappings()
            .all()
        )
        both_ready = len(participants) == 2 and all(row["ready"] for row in participants)
        status = {
            "questions": [{"id": row["id"], "text": row["text"]} for row in questions],
            "participant_name": participant["name"],
            "participant_count": len(participants),
            "own_ready": bool(participant["ready"]),
            "partner_ready": any(
                row["id"] != participant["id"] and row["ready"] for row in participants
            ),
            "own_answers": {
                row["question_id"]: row["text"] for row in own_answers
            },
            "results": None,
        }
        if both_ready:
            all_answers = (
                connection.execute(
                    text(
                        """
                        SELECT p.id AS participant_id, p.name, q.position,
                               q.text AS question, a.text AS answer
                        FROM participants p
                        JOIN answers a ON a.participant_id = p.id
                        JOIN questions q ON q.id = a.question_id
                        WHERE p.room_id = :room_id
                        ORDER BY p.id, q.position
                        """
                    ),
                    {"room_id": room_id},
                )
                .mappings()
                .all()
            )
            grouped: dict[int, dict] = {}
            for row in all_answers:
                participant_result = grouped.setdefault(
                    row["participant_id"],
                    {"name": row["name"], "answers": []},
                )
                participant_result["answers"].append(
                    {
                        "question": row["question"],
                        "answer": row["answer"],
                        "position": row["position"],
                    }
                )
            status["results"] = list(grouped.values())
        return status


@app.put("/api/rooms/{room_id}/answers")
def save_answers(
    room_id: str,
    request: AnswersRequest,
    participant_token: str | None = Header(default=None, alias="X-Participant-Token"),
) -> dict[str, str]:
    with database() as connection:
        require_room(connection, room_id)
        participant = participant_for(
            connection, room_id, participant_token, lock=True
        )
        if participant["ready"]:
            raise HTTPException(status_code=409, detail="Javoblar tasdiqlangandan keyin o‘zgarmaydi.")
        questions = (
            connection.execute(
                text("SELECT id FROM questions WHERE room_id = :room_id ORDER BY position"),
                {"room_id": room_id},
            )
            .mappings()
            .all()
        )
        if len(questions) != 3:
            raise HTTPException(status_code=500, detail="Xona savollari noto‘g‘ri saqlangan.")
        for question, answer in zip(questions, request.answers):
            connection.execute(
                text(
                    """
                    INSERT INTO answers (participant_id, question_id, text)
                    VALUES (:participant_id, :question_id, :text)
                    ON CONFLICT(participant_id, question_id) DO UPDATE SET text = EXCLUDED.text
                    """
                ),
                {
                    "participant_id": participant["id"],
                    "question_id": question["id"],
                    "text": answer,
                },
            )
    return {"message": "Javoblar saqlandi."}


@app.post("/api/rooms/{room_id}/ready")
def confirm_ready(
    room_id: str,
    participant_token: str | None = Header(default=None, alias="X-Participant-Token"),
) -> dict[str, str]:
    with database() as connection:
        require_room(connection, room_id)
        participant = participant_for(
            connection, room_id, participant_token, lock=True
        )
        if participant["ready"]:
            return {"message": "Siz allaqachon tayyorsiz."}
        answer_count = connection.execute(
            text("SELECT COUNT(*) AS count FROM answers WHERE participant_id = :participant_id"),
            {"participant_id": participant["id"]},
        ).mappings().one()["count"]
        if answer_count != 3:
            raise HTTPException(status_code=400, detail="Avval uchala javobni saqlang.")
        connection.execute(
            text("UPDATE participants SET ready = TRUE WHERE id = :participant_id"),
            {"participant_id": participant["id"]},
        )
    return {"message": "Tayyor."}
