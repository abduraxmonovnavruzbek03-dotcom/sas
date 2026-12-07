import { FormEvent, useCallback, useEffect, useRef, useState } from "react";

const API_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000/api";

type Question = { id: number; text: string };
type Result = {
  name: string;
  answers: { question: string; answer: string; position: number }[];
};
type RoomStatus = {
  questions: Question[];
  participant_name: string;
  participant_count: number;
  own_ready: boolean;
  partner_ready: boolean;
  own_answers: Record<number, string>;
  results: Result[] | null;
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, init);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : "Xatolik yuz berdi.";
    throw new Error(detail);
  }
  return body as T;
}

function App() {
  const roomId = window.location.pathname.match(/^\/room\/([a-f0-9]+)\/?$/i)?.[1];
  return roomId ? <Room roomId={roomId} /> : <Home />;
}

function Brand() {
  return (
    <a className="brand" href="/" aria-label="BlindAnswer bosh sahifasi">
      <span className="brand-mark">b</span>
      <span>blind<span className="brand-light">answer</span></span>
    </a>
  );
}

function Home() {
  const [questions, setQuestions] = useState(["", "", ""]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  function updateQuestion(index: number, value: string) {
    setQuestions((current) => current.map((question, i) => (i === index ? value : question)));
  }

  async function createRoom(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await request<{ room_id: string }>("/rooms", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ questions }),
      });
      window.location.href = `/room/${result.room_id}`;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Xona yaratib bo‘lmadi.");
      setBusy(false);
    }
  }

  return (
    <main className="page-shell">
      <header className="topbar"><Brand /><span className="topbar-note">Ikki kishi. Uch savol. Rost javoblar.</span></header>
      <section className="hero">
        <div className="hero-copy">
          <div className="eyebrow"><span className="eyebrow-dot" /> Samimiy suhbat uchun</div>
          <h1>Bir-biringizni<br /><span>boshqacha</span> taning.</h1>
          <p>Uchta savol yozing, javoblarni alohida bering va ikkalangiz ham tayyor bo‘lganda natijalarni birga ko‘ring.</p>
          <div className="hero-points">
            <div><span className="point-icon">↗</span> Javoblar yashirin saqlanadi</div>
            <div><span className="point-icon">✳</span> Faqat ikki ishtirokchi</div>
          </div>
        </div>
        <div className="create-card">
          <div className="card-heading">
            <div><span className="section-kicker">BOSHLASH</span><h2>Xona yaratish</h2></div>
            <span className="card-symbol">✎</span>
          </div>
          <p className="card-description">O‘zingiz istagan uchta savolni kiriting.</p>
          <form onSubmit={createRoom}>
            <label className="field-label">Savollar <span>3 ta</span></label>
            <div className="question-inputs">
              {questions.map((question, index) => (
                <div className="question-input" key={index}>
                  <span>{String(index + 1).padStart(2, "0")}</span>
                  <input
                    value={question}
                    onChange={(event) => updateQuestion(index, event.target.value)}
                    placeholder={["Sizni nima xursand qiladi?", "Eng katta orzuingiz nima?", "Mukammal kun qanday o‘tadi?"][index]}
                    maxLength={300}
                    required
                    aria-label={`${index + 1}-savol`}
                  />
                </div>
              ))}
            </div>
            {error && <div className="error-box" role="alert">{error}</div>}
            <button className="button button-primary full-button" disabled={busy}>
              {busy ? "Yaratilmoqda..." : "Xona yaratish"} <span aria-hidden="true">→</span>
            </button>
            <div className="privacy-note"><span>♧</span> Javoblar tayyor bo‘lmaguncha bir-biringizga ko‘rinmaydi.</div>
          </form>
        </div>
      </section>
      <footer className="footer"><Brand /><span>Yaxshi suhbatlar shu yerdan boshlanadi.</span></footer>
    </main>
  );
}

function Room({ roomId }: { roomId: string }) {
  const storageKey = `blindanswer:${roomId}`;
  const [token, setToken] = useState(() => localStorage.getItem(storageKey) ?? "");
  const [status, setStatus] = useState<RoomStatus | null>(null);
  const [answers, setAnswers] = useState<Record<number, string>>({});
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const dirtyRef = useRef(false);
  const shareUrl = `${window.location.origin}/room/${roomId}`;

  const loadStatus = useCallback(async (currentToken: string) => {
    try {
      const next = await request<RoomStatus>(`/rooms/${roomId}/status`, {
        headers: { "X-Participant-Token": currentToken },
      });
      setStatus(next);
      if (!dirtyRef.current) {
        setAnswers(next.own_answers);
        setDirty(false);
      }
      setError("");
    } catch (reason) {
      if (reason instanceof Error && reason.message.includes("tokeni")) {
        localStorage.removeItem(storageKey);
        setToken("");
        setStatus(null);
      } else {
        setError(reason instanceof Error ? reason.message : "Xonani yuklab bo‘lmadi.");
      }
    }
  }, [roomId, storageKey]);

  useEffect(() => {
    if (!token) return;
    void loadStatus(token);
    const timer = window.setInterval(() => void loadStatus(token), 2000);
    return () => window.clearInterval(timer);
  }, [token, loadStatus]);

  async function joinRoom(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await request<{ participant_token: string }>(`/rooms/${roomId}/join`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      });
      localStorage.setItem(storageKey, result.participant_token);
      setToken(result.participant_token);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Xonaga qo‘shilib bo‘lmadi.");
    } finally {
      setBusy(false);
    }
  }

  function changeAnswer(questionId: number, value: string) {
    setAnswers((current) => ({ ...current, [questionId]: value }));
    dirtyRef.current = true;
    setDirty(true);
  }

  async function saveAnswers(event: FormEvent) {
    event.preventDefault();
    if (!token || !status) return;
    setBusy(true);
    setError("");
    try {
      await request(`/rooms/${roomId}/answers`, {
        method: "PUT",
        headers: { "Content-Type": "application/json", "X-Participant-Token": token },
        body: JSON.stringify({ answers: status.questions.map((question) => answers[question.id] ?? "") }),
      });
      dirtyRef.current = false;
      setDirty(false);
      await loadStatus(token);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Javoblarni saqlab bo‘lmadi.");
    } finally {
      setBusy(false);
    }
  }

  async function confirmReady() {
    if (!token) return;
    setBusy(true);
    setError("");
    try {
      await request(`/rooms/${roomId}/ready`, {
        method: "POST",
        headers: { "X-Participant-Token": token },
      });
      await loadStatus(token);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Tayyor holatini saqlab bo‘lmadi.");
    } finally {
      setBusy(false);
    }
  }

  if (!token) {
    return (
      <main className="page-shell room-shell">
        <header className="topbar"><Brand /><a className="back-link" href="/">Bosh sahifa</a></header>
        <section className="join-wrap">
          <div className="join-card">
            <span className="section-kicker">SIZNI TAKLIF QILISHDI</span>
            <h1>Xonaga qo‘shiling</h1>
            <p>Ismingizni kiriting va savollarga javob berishni boshlang.</p>
            <form onSubmit={joinRoom}>
              <label className="field-label" htmlFor="participant-name">Ismingiz</label>
              <input id="participant-name" className="text-input" value={name} onChange={(event) => setName(event.target.value)} maxLength={50} required placeholder="Masalan, Dilnoza" />
              {error && <div className="error-box" role="alert">{error}</div>}
              <button className="button button-primary full-button" disabled={busy}>{busy ? "Qo‘shilmoqda..." : "Xonaga qo‘shilish"} <span>→</span></button>
            </form>
            <p className="privacy-note"><span>♧</span> Xonada faqat ikki ishtirokchi bo‘lishi mumkin.</p>
          </div>
        </section>
      </main>
    );
  }

  if (!status) {
    return <main className="page-shell room-shell"><header className="topbar"><Brand /></header><div className="loading-state">{error || "Xona yuklanmoqda..."}</div></main>;
  }

  const telegramLink = `https://t.me/share/url?url=${encodeURIComponent(shareUrl)}&text=${encodeURIComponent("BlindAnswer xonasiga qo‘shiling!")}`;
  const complete = status.questions.length === 3 && status.questions.every((question) => (answers[question.id] ?? "").trim());

  return (
    <main className="page-shell room-shell">
      <header className="topbar"><Brand /><div className="room-actions"><span className="room-badge"><span /> Xona faol</span><a className="share-link" href={telegramLink} target="_blank" rel="noreferrer">Telegramda ulashish ↗</a></div></header>
      <section className="room-content">
        <div className="room-title-row">
          <div><span className="section-kicker">SALOM, {status.participant_name.toLocaleUpperCase()}</span><h1>{status.results ? "Natijalar" : "Javob berish"}</h1><p>{status.results ? "Javoblaringizni birgalikda ko‘ring." : "Javoblaringiz ikkinchi ishtirokchi tayyor bo‘lmaguncha maxfiy."}</p></div>
          <div className="step-count"><span>3</span> ta savol</div>
        </div>
        {error && <div className="error-box room-error" role="alert">{error}</div>}
        {status.results ? (
          <Results results={status.results} />
        ) : (
          <div className="room-grid">
            <form className="answers-card" onSubmit={saveAnswers}>
              <div className="answers-heading"><div><span className="section-kicker">SIZNING NAVBATINGIZ</span><h2>Savollar</h2></div><span className="question-mark">✳</span></div>
              {status.questions.map((question, index) => (
                <label className="answer-field" key={question.id}>
                  <span><b>{String(index + 1).padStart(2, "0")}</b>{question.text}</span>
                  <textarea
                    value={answers[question.id] ?? ""}
                    onChange={(event) => changeAnswer(question.id, event.target.value)}
                    disabled={status.own_ready || busy}
                    maxLength={1000}
                    placeholder="Javobingizni yozing..."
                    required
                    rows={2}
                  />
                </label>
              ))}
              {status.own_ready ? (
                <div className="ready-confirmation"><span className="checkmark">✓</span><div><strong>Siz tayyorsiz!</strong><span>Javoblaringiz qulflandi.</span></div></div>
              ) : (
                <div className="answer-actions">
                  <button className="button button-secondary" type="submit" disabled={!complete || !dirty || busy}>Javoblarni saqlash</button>
                  <button className="button button-primary" type="button" onClick={confirmReady} disabled={!complete || dirty || busy}>Tayyor <span>→</span></button>
                </div>
              )}
            </form>
            <aside className="waiting-card">
              <div className="waiting-icon">{status.partner_ready ? <span className="pulse-dot" /> : "◷"}</div>
              <span className="section-kicker">KEYINGI QADAM</span>
              <h2>{status.own_ready ? "Kutib turing" : "Maxfiylik birinchi o‘rinda"}</h2>
              <p>{status.own_ready
                ? status.participant_count < 2
                  ? "Javoblaringiz saqlandi. Ikkinchi ishtirokchi qo‘shilishini kuting."
                  : status.partner_ready
                    ? "Ikkalangiz ham tayyorsiz. Natijalar ochilmoqda..."
                    : "Javoblaringiz qulflandi. Ikkinchi ishtirokchi tayyor bo‘lishi bilan natijalar ochiladi."
                : "Ikkala ishtirokchi ham “Tayyor” tugmasini bosmaguncha javoblar bir-biriga ko‘rinmaydi."}</p>
              <div className="participant-state">
                <span className="state-avatar">{status.participant_name.slice(0, 1).toLocaleUpperCase()}</span>
                <div><strong>{status.participant_name} (siz)</strong><small>{status.own_ready ? "Tayyor ✓" : "Javob bermoqda"}</small></div>
              </div>
              <div className="participant-state">
                <span className="state-avatar muted">{status.participant_count > 1 ? "2" : "?"}</span>
                <div><strong>{status.participant_count > 1 ? "Ikkinchi ishtirokchi" : "Ishtirokchi kutilmoqda"}</strong><small>{status.participant_count > 1 ? status.partner_ready ? "Tayyor ✓" : "Javob bermoqda" : "Havolani ulashing"}</small></div>
              </div>
              <a className="invite-link" href={telegramLink} target="_blank" rel="noreferrer">Telegram orqali taklif qilish <span>↗</span></a>
            </aside>
          </div>
        )}
      </section>
      <footer className="footer"><Brand /><span>Javoblar faqat ikkalangiz tayyor bo‘lganda ochiladi.</span></footer>
    </main>
  );
}

function Results({ results }: { results: Result[] }) {
  return (
    <section className="results-card">
      <div className="results-intro"><span className="result-sparkle">✳</span><div><span className="section-kicker">IKKALANGIZ HAM TAYYORSIZ</span><h2>Natijalar ochildi!</h2></div></div>
      <div className="result-people">
        {results.map((person, index) => (
          <article className="result-person" key={`${person.name}-${index}`}>
            <div className="person-heading"><span className="person-avatar">{person.name.slice(0, 1).toLocaleUpperCase()}</span><div><span className="section-kicker">ISHTIROKCHI {index + 1}</span><h3>{person.name}</h3></div></div>
            {person.answers.map((item) => (
              <div className="result-answer" key={item.position}><span>{item.question}</span><p>{item.answer}</p></div>
            ))}
          </article>
        ))}
      </div>
      <a className="button button-secondary back-home" href="/">Yangi xona yaratish <span>→</span></a>
    </section>
  );
}

export default App;
