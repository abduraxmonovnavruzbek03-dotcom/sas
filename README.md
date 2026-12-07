# BlindAnswer

BlindAnswer is a two-person question-and-answer application. A room creator writes exactly three questions, shares the room link, and both participants answer independently. Answers stay private until both participants confirm with **Tayyor**. The API enforces the participant limit, answer lock, and reveal rule.

## Project structure

```text
.
├── backend/
│   ├── Dockerfile
│   ├── main.py
│   └── requirements.txt
├── frontend/
│   ├── Dockerfile
│   ├── nginx.conf
│   ├── package.json
│   └── src/
├── .dockerignore
├── .env.example
├── docker-compose.yml
└── README.md
```

The backend uses FastAPI and PostgreSQL. The React/Vite frontend is built into static assets and served by Nginx; Nginx proxies `/api/` requests to FastAPI. PostgreSQL data is kept in the named `postgres_data` Docker volume. The database and backend ports are not published on the host.

## Requirements

- Docker Engine with the Compose plugin
- Git for VPS updates

## Run locally with Docker Compose

From the project root, copy the example environment file and set a private password:

```powershell
Copy-Item .env.example .env
```

Edit `.env` and replace `POSTGRES_PASSWORD`. On Ubuntu or another Unix shell:

```sh
cp .env.example .env
openssl rand -hex 32
# Put the generated value in POSTGRES_PASSWORD in .env
```

Validate the Compose configuration and build/start the services:

```sh
docker compose config
docker compose up --build -d
docker compose ps
```

Open `http://localhost:8080` (or the port configured by `HTTP_PORT`). The interactive API documentation is at `http://localhost:8080/api/docs`; the API health endpoint is `http://localhost:8080/api/health`.

The first startup creates the PostgreSQL schema automatically after the database health check succeeds. Do not remove the `postgres_data` volume when updating if the database contents should be preserved.

### Environment variables

| Variable | Purpose | Default |
| --- | --- | --- |
| `POSTGRES_DB` | PostgreSQL database name | `blindanswer` |
| `POSTGRES_USER` | PostgreSQL application user | `blindanswer` |
| `POSTGRES_PASSWORD` | PostgreSQL password; required | No default |
| `HTTP_PORT` | Host port for Nginx | `8080` |
| `CORS_ALLOWED_ORIGINS` | Optional comma-separated browser origins for direct cross-origin API access | Empty |

Compose reads `.env` for interpolation. `.env` is excluded from Docker build contexts and Git. The production frontend calls the API through same-origin `/api`, so CORS does not need to be enabled for the normal deployment.

## VPS deployment

Install Docker Engine and the Docker Compose plugin on the Ubuntu VPS, then allow inbound traffic to the chosen HTTP port in the VPS firewall. Clone the repository and prepare environment settings:

```sh
git clone https://github.com/abduraxmonovnavruzbek03-dotcom/sas.git blindanswer
cd blindanswer
cp .env.example .env
nano .env
```

Set a unique, long `POSTGRES_PASSWORD` and set `HTTP_PORT=80` if this container should receive public HTTP traffic directly. Start the stack:

```sh
docker compose config
docker compose up --build -d
docker compose ps
curl --fail http://localhost/api/health
```

The frontend container is the only service with a published port. PostgreSQL is attached to an internal Docker network; FastAPI is reachable by Nginx over the private Compose network and has no host-published port. For public use, terminate HTTPS at a TLS reverse proxy on the VPS and proxy requests to the configured frontend port.

API docs: `http://YOUR_HOST/api/docs` (or `https://YOUR_DOMAIN/api/docs` when HTTPS is configured).

## Update and restart

From the cloned project directory:

```sh
git pull --ff-only origin main
docker compose up --build -d
docker compose ps
docker compose logs --tail=100
```

Restart without rebuilding:

```sh
docker compose restart
```

Stop containers while retaining database data:

```sh
docker compose down
```

The persistent PostgreSQL data volume remains intact after `docker compose down`. Avoid `docker compose down -v` unless intentionally deleting all stored rooms, questions, participants, and answers.

## Privacy and room rules

- Rooms contain exactly three questions and accept at most two participants; concurrent joins are serialized by locking the room row in PostgreSQL.
- Participant tokens use a cryptographically secure random source; only SHA-256 token hashes are stored.
- Each participant can read only their own saved answers while waiting.
- PostgreSQL row locks serialize saving and ready confirmation for a participant. Once ready, answer edits are rejected.
- Both answer sets are added to status responses only when there are exactly two participants and both are ready. Status responses use `Cache-Control: no-store`.
- The frontend polls room status every two seconds.
