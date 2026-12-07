import hashlib
import os
import secrets
import uuid
from contextlib import contextmanager
from typing import Iterator

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator
import psycopg
from psycopg.rows import dict_row


@contextmanager
def database() -> Iterator[psycopg.Connection]:
    connection = psycopg.connect(
        host=os.environ.get("DB_HOST", "localhost"),
        port=os.environ.get("DB_PORT", "5432"),
        dbname=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        connect_timeout=5,
        row_factory=dict_row,
    )
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> None:
    with database() as connection:
        connection.execute("SELECT pg_advisory_xact_lock(1112292932)")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS rooms (
                id TEXT PRIMARY KEY,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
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
        connection.execute(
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
        connection.execute(
            "CREATE INDEX IF NOT EXISTS participants_room_id ON participants(room_id)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS answers (
                participant_id BIGINT NOT NULL REFERENCES participants(id) ON DELETE CASCADE,
                question_id BIGINT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
                text TEXT NOT NULL,
                PRIMARY KEY (participant_id, question_id)
            )
            """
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
    connection: psycopg.Connection,
    room_id: str,
    token: str | None,
    *,
    lock: bool = False,
) -> dict:
    if not token:
        raise HTTPException(status_code=401, detail="Ishtirokchi tokeni kerak.")
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    query = "SELECT * FROM participants WHERE room_id = %s AND token_hash = %s"
    if lock:
        query += " FOR UPDATE"
    participant = connection.execute(query, (room_id, token_hash)).fetchone()
    if participant is None:
        raise HTTPException(status_code=401, detail="Ishtirokchi tokeni noto‘g‘ri.")
    return participant


def require_room(connection: psycopg.Connection, room_id: str) -> None:
    if connection.execute("SELECT 1 FROM rooms WHERE id = %s", (room_id,)).fetchone() is None:
        raise HTTPException(status_code=404, detail="Xona topilmadi.")


@app.get("/api/health")
def health() -> dict[str, str]:
    with database() as connection:
        connection.execute("SELECT 1")
    return {"status": "ok"}


@app.post("/api/rooms", status_code=201)
def create_room(request: CreateRoomRequest) -> dict[str, str]:
    room_id = uuid.uuid4().hex
    with database() as connection:
        connection.execute("INSERT INTO rooms (id) VALUES (%s)", (room_id,))
        connection.executemany(
            "INSERT INTO questions (room_id, position, text) VALUES (%s, %s, %s)",
            [(room_id, position, question) for position, question in enumerate(request.questions)],
        )
    return {"room_id": room_id}


@app.post("/api/rooms/{room_id}/join", status_code=201)
def join_room(room_id: str, request: JoinRoomRequest) -> dict[str, str]:
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with database() as connection:
        room = connection.execute(
            "SELECT id FROM rooms WHERE id = %s FOR UPDATE",
            (room_id,),
        ).fetchone()
        if room is None:
            raise HTTPException(status_code=404, detail="Xona topilmadi.")
        participant_count = connection.execute(
            "SELECT COUNT(*) AS count FROM participants WHERE room_id = %s",
            (room_id,),
        ).fetchone()["count"]
        if participant_count >= 2:
            raise HTTPException(status_code=409, detail="Xona to‘la.")
        connection.execute(
            "INSERT INTO participants (room_id, name, token_hash) VALUES (%s, %s, %s)",
            (room_id, request.name, token_hash),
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
        questions = connection.execute(
            "SELECT id, text FROM questions WHERE room_id = %s ORDER BY position",
            (room_id,),
        ).fetchall()
        participants = connection.execute(
            "SELECT id, name, ready FROM participants WHERE room_id = %s ORDER BY id",
            (room_id,),
        ).fetchall()
        own_answers = connection.execute(
            """
            SELECT question_id, text FROM answers
            WHERE participant_id = %s
            """,
            (participant["id"],),
        ).fetchall()
        both_ready = len(participants) == 2 and all(row["ready"] for row in participants)
        response = {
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
            all_answers = connection.execute(
                """
                SELECT p.id AS participant_id, p.name, q.id AS question_id,
                       q.position, q.text AS question, a.text AS answer
                FROM participants p
                JOIN answers a ON a.participant_id = p.id
                JOIN questions q ON q.id = a.question_id
                WHERE p.room_id = %s
                ORDER BY p.id, q.position
                """,
                (room_id,),
            ).fetchall()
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
            response["results"] = list(grouped.values())
        return response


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
        questions = connection.execute(
            "SELECT id FROM questions WHERE room_id = %s ORDER BY position",
            (room_id,),
        ).fetchall()
        if len(questions) != 3:
            raise HTTPException(status_code=500, detail="Xona savollari noto‘g‘ri saqlangan.")
        for question, answer in zip(questions, request.answers):
            connection.execute(
                """
                INSERT INTO answers (participant_id, question_id, text)
                VALUES (%s, %s, %s)
                ON CONFLICT(participant_id, question_id) DO UPDATE SET text = EXCLUDED.text
                """,
                (participant["id"], question["id"], answer),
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
            "SELECT COUNT(*) AS count FROM answers WHERE participant_id = %s",
            (participant["id"],),
        ).fetchone()["count"]
        if answer_count != 3:
            raise HTTPException(status_code=400, detail="Avval uchala javobni saqlang.")
        connection.execute(
            "UPDATE participants SET ready = TRUE WHERE id = %s",
            (participant["id"],),
        )
    return {"message": "Tayyor."}
