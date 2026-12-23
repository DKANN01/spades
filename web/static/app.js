// Spades web client. Single-player v1 — terminal-style theme.

const SUIT_CHAR = { C: "\u2663", D: "\u2666", H: "\u2665", S: "\u2660" };
const SUIT_RED = new Set(["H", "D"]);
const SEAT_CLASS = { 0: "p-you", 1: "p-west", 2: "p-partner", 3: "p-east" };

const app = document.getElementById("app");
const scoreEl = document.getElementById("score");
const gameHeader = document.getElementById("game-header");
const homeBtn = document.getElementById("home-btn");
const quitBtn = document.getElementById("quit-btn");

let state = null;                 // server-authoritative state
let gameId = localStorage.getItem("spades.gameId");

// Render state: lags the server state so AI plays can animate one-by-one
// with a 0.25s delay. `displayTrick` is the list of plays we've revealed so
// far; the server's `state.trick` is always a superset of it.
let displayTrick = [];
let displayTrickIdx = 0;
let trickAutoAdvanceTimer = null;
let trickCountdownInterval = null;

// Blind bidding: the user must decide to peek or bid blind BEFORE their
// hand is visible. Tracked per-hand (reset when dealer changes).
let bidChoice = null;   // null | "look" | "blind"
let lastDealerSeen = null;

function cancelAutoAdvance() {
  if (trickAutoAdvanceTimer) { clearTimeout(trickAutoAdvanceTimer); trickAutoAdvanceTimer = null; }
  if (trickCountdownInterval) { clearInterval(trickCountdownInterval); trickCountdownInterval = null; }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function showRulesModal() {
  const tpl = document.getElementById("tpl-rules");
  const node = tpl.content.cloneNode(true).firstElementChild;
  const close = () => node.remove();
  node.querySelector(".rules-close").addEventListener("click", close);
  node.addEventListener("click", (e) => { if (e.target === node) close(); });
  document.body.appendChild(node);
}

function showHeader(show) {
  if (!gameHeader) return;
  gameHeader.classList.toggle("hidden", !show);
  gameHeader.classList.toggle("flex", show);
}

function quitToHome({ confirmFirst = true } = {}) {
  if (confirmFirst && state && state.phase !== "game_end") {
    if (!confirm("Quit this game? Your progress will be lost.")) return;
  }
  cancelAutoAdvance();
  displayTrick = [];
  displayTrickIdx = 0;
  localStorage.removeItem("spades.gameId");
  gameId = null;
  state = null;
  renderLanding();
}

if (homeBtn) homeBtn.addEventListener("click", () => quitToHome());
if (quitBtn) quitBtn.addEventListener("click", () => quitToHome());

async function api(path, body) {
  const opts = body
    ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : { method: /^\/api\/(next_hand|next_trick)/.test(path) ? "POST" : "GET" };
  const r = await fetch(path, opts);
  if (!r.ok) {
    const t = await r.text();
    throw new Error(`${r.status}: ${t}`);
  }
  return r.json();
}

function el(tag, cls, children) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (children != null) {
    if (Array.isArray(children)) children.forEach((c) => c && n.appendChild(typeof c === "string" ? document.createTextNode(c) : c));
    else if (typeof children === "string") n.textContent = children;
    else n.appendChild(children);
  }
  return n;
}

function cardArt(str, { playable = false, dim = false, small = false, onClick } = {}) {
  // Render a card as 5-line ASCII art in a <pre>, matching spades.py's card_art.
  if (!str) {
    // Face-down placeholder (none drawn mid-play — leave empty).
    const n = document.createElement("pre");
    n.className = `card-art ${small ? "sm" : ""} dim`;
    n.textContent = "┌─────┐\n│     │\n│     │\n│     │\n└─────┘";
    return n;
  }
  const rank = str.slice(0, -1);
  const suit = str.slice(-1);
  const r = rank === "T" ? "10" : rank;
  const s = SUIT_CHAR[suit];
  const colorCls = SUIT_RED.has(suit) ? "suit-red" : "suit-light";
  const top = `${r}${s}`;
  const bot = `${s}${r}`;
  const topPad = " ".repeat(Math.max(0, 5 - top.length));
  const botPad = " ".repeat(Math.max(0, 5 - bot.length));
  const n = document.createElement("pre");
  n.className = `card-art ${small ? "sm" : ""} ${playable ? "playable" : ""} ${dim ? "dim" : ""}`;
  n.innerHTML =
    "┌─────┐\n" +
    `│<span class="${colorCls}">${top}</span>${topPad}│\n` +
    "│     │\n" +
    `│${botPad}<span class="${colorCls}">${bot}</span>│\n` +
    "└─────┘";
  if (playable && onClick) n.addEventListener("click", onClick);
  return n;
}

function playerLabel(seat) {
  return state.player_names[seat];
}

function playerSpan(seat) {
  const sp = document.createElement("span");
  sp.className = SEAT_CLASS[seat];
  sp.textContent = playerLabel(seat);
  return sp;
}

function renderScore() {
  if (!state) { scoreEl.textContent = ""; return; }
  const p = state.team_scores;
  const b = state.team_bags;
  scoreEl.innerHTML =
    `<span class="p-you">Us</span> ${p[0]} ` +
    `<span class="opacity-60">bags ${b[0]}</span>  |  ` +
    `<span class="p-west">Opp</span> ${p[1]} ` +
    `<span class="opacity-60">bags ${b[1]}</span>`;
}

function renderLanding() {
  showHeader(false);
  const tpl = document.getElementById("tpl-landing");
  app.innerHTML = "";
  app.appendChild(tpl.content.cloneNode(true));
  document.querySelectorAll(".landing-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const mode = btn.getAttribute("data-mode");
      if (mode === "single") renderSetup();
      else renderMultiPlaceholder();
    });
  });
}

function renderSetup() {
  showHeader(false);
  const tpl = document.getElementById("tpl-setup");
  app.innerHTML = "";
  app.appendChild(tpl.content.cloneNode(true));
  document.getElementById("start-btn").addEventListener("click", startGame);
  document.getElementById("back-btn").addEventListener("click", renderLanding);
  const rulesBtn = document.getElementById("rules-btn");
  if (rulesBtn) rulesBtn.addEventListener("click", showRulesModal);
  app.querySelectorAll("[data-home]").forEach((el) =>
    el.addEventListener("click", renderLanding)
  );
}

function renderMultiPlaceholder() {
  showHeader(false);
  const tpl = document.getElementById("tpl-multi");
  app.innerHTML = "";
  app.appendChild(tpl.content.cloneNode(true));
  document.getElementById("back-btn").addEventListener("click", renderLanding);
  app.querySelectorAll("[data-home]").forEach((el) =>
    el.addEventListener("click", renderLanding)
  );
}

async function startGame() {
  const difficulty = document.getElementById("difficulty").value;
  const partner_style = document.getElementById("partner").value;
  const s = await api("/api/new", { difficulty, partner_style });
  gameId = s.game_id;
  localStorage.setItem("spades.gameId", gameId);
  setState(s);
}

function setState(s) {
  state = s;
  showHeader(true);
  renderScore();
  // New hand → reset the blind-vs-look choice.
  if (s.dealer !== lastDealerSeen) {
    lastDealerSeen = s.dealer;
    bidChoice = null;
  }
  // Once bidding is over, the hand is always visible.
  if (s.phase !== "bid" && bidChoice === null) bidChoice = "look";
  // If a new trick has started since the last render, clear what we show
  // first so the previous trick's cards aren't still on the table when the
  // AI plays stream in for the new one.
  if (s.trick_idx !== displayTrickIdx) {
    displayTrick = [];
    displayTrickIdx = s.trick_idx;
  }
  render();
  animateCatchUp();
}

// Reveal any new plays in state.trick that aren't yet in displayTrick, with
// a 250ms stagger between each so the human can see the AIs act.
async function animateCatchUp() {
  if (!state) return;
  const target = state.trick || [];
  while (displayTrick.length < target.length) {
    // First card shown immediately; subsequent cards get the pause.
    if (displayTrick.length > 0) await sleep(250);
    // Guard: state may have changed while we were sleeping.
    if (!state || state.trick_idx !== displayTrickIdx) return;
    displayTrick.push(target[displayTrick.length]);
    render();
  }
  // When the trick is complete, start the auto-advance timer.
  if (state.phase === "trick_complete" && displayTrick.length === 4) {
    startAutoAdvance();
  }
}

function startAutoAdvance() {
  cancelAutoAdvance();
  let secondsLeft = 5;
  updateTimerLabel(secondsLeft);
  trickCountdownInterval = setInterval(() => {
    secondsLeft -= 1;
    updateTimerLabel(secondsLeft);
  }, 1000);
  trickAutoAdvanceTimer = setTimeout(advanceTrick, 5000);
}

function updateTimerLabel(secs) {
  const btn = document.getElementById("next-trick-btn");
  if (btn) btn.textContent = `Next trick (${Math.max(0, secs)})`;
}

async function advanceTrick() {
  cancelAutoAdvance();
  try {
    const s = await api(`/api/next_trick/${gameId}`);
    setState(s);
  } catch (e) { alert(e.message); }
}

function render() {
  app.innerHTML = "";
  if (!state) return;

  const screen = el("div", "game-screen");

  // Top summary: dealer + phase/trick
  const summary = el("div", "game-summary");
  const dealerP = document.createElement("span");
  dealerP.innerHTML = "Dealer: ";
  dealerP.appendChild(playerSpan(state.dealer));
  summary.appendChild(dealerP);
  summary.appendChild(el("span", "", `Trick ${Math.min(state.trick_idx + 1, 13)}/13`));
  summary.appendChild(el("span", "", `Phase: ${state.phase}`));
  screen.appendChild(summary);

  // Trick cross: Partner (top), West (left), East (right), You (bottom)
  const table = el("div", "game-table");
  const trickBySeat = {};
  // Render from the client-side displayTrick, not the raw server state,
  // so AI plays appear one-by-one with a 0.25s delay.
  displayTrick.forEach(([pid, card]) => { trickBySeat[pid] = card; });
  const seatClass = { 0: "seat-you", 1: "seat-west", 2: "seat-partner", 3: "seat-east" };

  [2, 1, 3, 0].forEach((pid) => {
    const node = el("div", `seat ${seatClass[pid]}`);
    if (state.next_to_act === pid) node.classList.add("turn");
    node.appendChild(playerSpan(pid));
    node.lastChild.classList.add("seat-name");
    const bidStr =
      state.has_bid.includes(pid)
        ? `${state.blinds[pid] ? "blind " : ""}bid ${state.bids[pid]}  ·  tricks ${state.tricks_won[pid]}`
        : state.phase === "bid" ? "…" : "";
    node.appendChild(el("div", "seat-bid", bidStr));
    // Always render a card slot (fixed size in CSS) so the layout doesn't
    // reflow when a seat's card appears/disappears.
    const slot = el("div", "card-slot");
    const played = trickBySeat[pid];
    if (played) slot.appendChild(cardArt(played));
    node.appendChild(slot);
    table.appendChild(node);
  });
  screen.appendChild(table);

  app.appendChild(screen);

  // Phase-specific controls
  if (state.phase === "bid") {
    if (bidChoice === null) renderBlindChoice(screen);
    else if (state.next_to_act === 0) renderBidControls(screen);
  }
  else if (state.phase === "trick_complete" && displayTrick.length === 4)
    renderTrickComplete(screen);
  else if (state.phase === "hand_end") renderHandEnd(screen);
  else if (state.phase === "game_end") renderGameEnd(screen);

  // Your hand
  renderHand(screen);

  // Log + rounds
  renderLog(screen);
  renderRounds(screen);
}

function renderBlindChoice(parent) {
  // Shown BEFORE the user sees their hand. They must pick one.
  const box = el("div", "phase-panel");
  box.appendChild(el("div", "prompt", "Look at your hand, or bid blind?"));
  const row = el("div", "row");
  const lookBtn = el("button", "landing-btn", "Look at hand");
  lookBtn.addEventListener("click", () => {
    bidChoice = "look";
    render();
  });
  const blindBtn = el("button", "landing-btn", "Bid blind");
  blindBtn.addEventListener("click", () => {
    bidChoice = "blind";
    render();
  });
  row.appendChild(lookBtn);
  row.appendChild(blindBtn);
  box.appendChild(row);
  parent.appendChild(box);
}

function renderBidControls(parent) {
  const box = el("div", "phase-panel");
  const isBlind = bidChoice === "blind";
  box.appendChild(el("div", "prompt",
    isBlind ? "Enter your blind bid (0–13, 0 = blind nil)"
            : "Enter your bid (0–13)"));
  const row = el("div", "row");
  const input = document.createElement("input");
  input.type = "number"; input.min = 0; input.max = 13; input.value = 3;
  const btn = el("button", "landing-btn", isBlind ? "Bid blind" : "Bid");
  btn.addEventListener("click", async () => {
    try {
      const s = await api(`/api/bid/${gameId}`, {
        bid: parseInt(input.value, 10),
        blind: isBlind,
      });
      setState(s);
    } catch (e) { alert(e.message); }
  });
  row.appendChild(input);
  row.appendChild(btn);
  // Blind only: offer a back button so the user can change their mind
  // before committing (hand is still hidden at this point).
  if (isBlind) {
    const backBtn = el("button", "landing-btn", "Back");
    backBtn.addEventListener("click", () => {
      bidChoice = null;
      render();
    });
    row.appendChild(backBtn);
  }
  box.appendChild(row);
  parent.appendChild(box);
}

function renderTrickComplete(parent) {
  const winner = state.last_trick_winner;
  const box = el("div", "phase-panel");
  if (winner !== null && winner !== undefined) {
    const line = document.createElement("div");
    line.className = "prompt";
    line.appendChild(playerSpan(winner));
    line.appendChild(document.createTextNode(
      winner === 0 ? " win the trick" : " wins the trick"
    ));
    box.appendChild(line);
  }
  const btn = el("button", "landing-btn", "Next trick (5)");
  btn.id = "next-trick-btn";
  btn.addEventListener("click", advanceTrick);
  box.appendChild(btn);
  parent.appendChild(box);
}

function renderHandEnd(parent) {
  const last = state.hand_log[state.hand_log.length - 1];
  const delta = last && last.team_delta;
  const box = el("div", "phase-panel");
  if (delta) {
    const line = document.createElement("div");
    line.className = "prompt";
    line.innerHTML =
      `Hand result &mdash; <span class="p-you">Us</span>: ` +
      `${delta[0] >= 0 ? "+" : ""}${delta[0]}  ` +
      `<span class="p-west">Opp</span>: ${delta[1] >= 0 ? "+" : ""}${delta[1]}`;
    box.appendChild(line);
  }
  const label = state.game_over_pending ? "View results" : "Next hand";
  const btn = el("button", "landing-btn", label);
  btn.addEventListener("click", async () => {
    const s = await api(`/api/next_hand/${gameId}`);
    setState(s);
  });
  box.appendChild(btn);
  parent.appendChild(box);
}

function renderGameEnd(parent) {
  const won = state.winner_team === 0;
  const box = el("div", "phase-panel stats-panel");
  const title = el("div", "stats-title", won ? "You won!" : "Opponents won.");
  box.appendChild(title);
  box.appendChild(el("div", "prompt",
    `Final: ${state.team_scores[0]} – ${state.team_scores[1]}`));

  const you = state.human_stats || { hands: 0 };
  const game = state.game_stats || { hands: 0 };
  const fmt = (v) => (v === null || v === undefined) ? "—" : `${v}%`;
  const num = (v) => (v === undefined || v === null) ? "—" : String(v);

  const metrics = [
    ["Hands played", (s) => num(s.hands)],
    ["Average bid", (s) => num(s.avg_bid)],
    ["Bags per hand", (s) => num(s.avg_bags)],
    ["Over-bid", (s) => fmt(s.bid_over_pct)],
    ["Under-bid", (s) => fmt(s.bid_under_pct)],
    ["Exact bid", (s) => fmt(s.bid_exact_pct)],
    ["Nil bid rate", (s) => fmt(s.nil_rate_pct)],
    ["Nil success", (s) => fmt(s.nil_success_pct)],
    ["Blind bid rate", (s) => fmt(s.blind_rate_pct)],
    ["Blind success", (s) => fmt(s.blind_success_pct)],
  ];

  const grid = el("div", "stats-two-col");
  grid.appendChild(el("div", "stats-col-head", ""));
  grid.appendChild(el("div", "stats-col-head p-you", "Your stats"));
  grid.appendChild(el("div", "stats-col-head", "Game stats"));
  metrics.forEach(([label, pick]) => {
    grid.appendChild(el("div", "stats-label", label));
    grid.appendChild(el("div", "stats-val p-you", pick(you)));
    grid.appendChild(el("div", "stats-val", pick(game)));
  });
  box.appendChild(grid);

  const btn = el("button", "landing-btn", "New game");
  btn.addEventListener("click", () => {
    localStorage.removeItem("spades.gameId");
    gameId = null;
    state = null;
    renderLanding();
  });
  box.appendChild(btn);
  parent.appendChild(box);
}

function renderHand(parent) {
  // Keep the hand hidden until the user has chosen "look" (or bidding is
  // over). This prevents peeking at cards to "bid blind" after the fact.
  const hideHand = state.phase === "bid" && bidChoice !== "look";
  const wrap = el("div", "hand-wrap");
  wrap.appendChild(el("div", "hand-label",
    hideHand ? "Your hand (hidden until you choose)" : "Your hand"));
  if (hideHand) {
    const row = el("div", "hand-cards");
    for (let i = 0; i < 13; i++) {
      const back = document.createElement("pre");
      back.className = "card-art";
      back.textContent = "┌─────┐\n│░░░░░│\n│░░░░░│\n│░░░░░│\n└─────┘";
      back.style.opacity = "0.5";
      row.appendChild(back);
    }
    wrap.appendChild(row);
    parent.appendChild(wrap);
    return;
  }
  const legal = new Set(state.your_legal || []);
  const isPlay = state.phase === "play" && state.next_to_act === 0;
  const row = el("div", "hand-cards");
  state.your_hand.forEach((c) => {
    const playable = isPlay && legal.has(c);
    const dim = isPlay && !legal.has(c);
    row.appendChild(
      cardArt(c, {
        playable,
        dim,
        onClick: async () => {
          try {
            const s = await api(`/api/play/${gameId}`, { card: c });
            setState(s);
          } catch (e) { alert(e.message); }
        },
      })
    );
  });
  wrap.appendChild(row);
  parent.appendChild(wrap);
}

function renderRounds(parent) {
  const rounds = state.rounds || [];
  if (!rounds.length) return;
  const wrap = el("div", "rounds-panel");
  wrap.appendChild(el("div", "log-title", "Round_Log"));
  // Column header
  const hdr = document.createElement("div");
  hdr.className = "round-row round-hdr";
  hdr.innerHTML =
    `<span class="r-hand">#</span>` +
    `<span class="r-score p-you">Us</span>` +
    `<span class="r-delta"></span>` +
    `<span class="r-bag">b</span>` +
    `<span></span>` +
    `<span class="r-score p-west">Opp</span>` +
    `<span class="r-delta"></span>` +
    `<span class="r-bag">b</span>`;
  wrap.appendChild(hdr);
  rounds.forEach((r) => {
    const row = document.createElement("div");
    row.className = "round-row";
    const d0 = r.team_delta[0] >= 0 ? `+${r.team_delta[0]}` : `${r.team_delta[0]}`;
    const d1 = r.team_delta[1] >= 0 ? `+${r.team_delta[1]}` : `${r.team_delta[1]}`;
    row.innerHTML =
      `<span class="r-hand">${r.hand}</span>` +
      `<span class="r-score p-you">${r.team_scores[0]}</span>` +
      `<span class="r-delta">(${d0})</span>` +
      `<span class="r-bag">${r.team_bags[0]}</span>` +
      `<span></span>` +
      `<span class="r-score p-west">${r.team_scores[1]}</span>` +
      `<span class="r-delta">(${d1})</span>` +
      `<span class="r-bag">${r.team_bags[1]}</span>`;
    wrap.appendChild(row);
  });
  parent.appendChild(wrap);
}

function renderLog(parent) {
  if (!state.hand_log.length) return;
  const wrap = el("div", "log-panel");
  wrap.appendChild(el("div", "log-title", "Hand_Log"));
  state.hand_log.slice(-40).forEach((e) => {
    const line = document.createElement("div");
    if (e.kind === "bid") {
      line.appendChild(playerSpan(e.seat));
      line.appendChild(document.createTextNode(
        ` bid ${e.bid}${e.blind ? " (blind)" : ""}`
      ));
    } else if (e.kind === "play") {
      line.appendChild(playerSpan(e.seat));
      const suit = e.card.slice(-1);
      const colored = `<span class="${SUIT_RED.has(suit) ? "suit-red" : "suit-light"}">${e.card.replace("T","10")}</span>`;
      line.innerHTML = line.innerHTML + ` played ` + colored
        .replace(/C$/,"\u2663").replace(/D$/,"\u2666").replace(/H$/,"\u2665").replace(/S$/,"\u2660");
    } else if (e.kind === "trick_end") {
      line.textContent = "  → ";
      line.appendChild(playerSpan(e.winner));
      line.appendChild(document.createTextNode(
        e.winner === 0 ? " win the trick" : " wins the trick"
      ));
    } else if (e.kind === "hand_end") {
      line.textContent = `Hand scored: ${e.team_delta[0]} / ${e.team_delta[1]}`;
    }
    wrap.appendChild(line);
  });
  parent.appendChild(wrap);
}

async function init() {
  if (gameId) {
    try {
      const s = await api(`/api/state/${gameId}`);
      setState(s);
      return;
    } catch { localStorage.removeItem("spades.gameId"); }
  }
  renderLanding();
}

init();
