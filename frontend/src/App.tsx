import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Chess, Square } from 'chess.js';
import { Chessboard } from 'react-chessboard';
import { api, wsUrl, getInitData } from './api/client';
import { dict, Lang } from './i18n/dict';

type Game = any;
type User = any;

function useQueryGameId(): string | null {
  const p = new URLSearchParams(window.location.search);
  return p.get('game');
}

function fmtTime(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
}

function sideOf(game: Game, userId: number | null): 'white' | 'black' | null {
  if (!game || !userId) return null;
  if (game.white_id === userId) return 'white';
  if (game.black_id === userId) return 'black';
  return null;
}

function statusText(game: Game, lang: Lang, myColor: 'white' | 'black' | null): string {
  const d = dict[lang];
  if (!game) return '';
  if (game.status === 'waiting') return d.waitingOpponent;
  if (game.status === 'finished' || game.status === 'aborted') {
    const reasonMap: Record<string, string> = {
      mate: d.checkmate,
      stalemate: d.stalemate,
      flag: d.flag,
      resign: d.resigned,
      draw_agreed: d.drawAgreed,
      repetition: d.repetition,
      fifty: d.fifty,
      insufficient: d.insufficient,
      aborted: d.aborted,
    };
    const reason = reasonMap[game.finish_reason] || (game.finish_reason || '');
    let result: string = d.drawResult;
    if (game.result === 'white') result = d.whiteWins;
    if (game.result === 'black') result = d.blackWins;
    return `${d.gameOver}: ${result}${reason ? ` (${reason})` : ''}`;
  }
  if (myColor) return game.turn === myColor ? d.yourTurn : d.opponentTurn;
  return game.turn === 'white' ? 'White to move' : 'Black to move';
}

function parseMoves(pgn: string): string[] {
  if (!pgn) return [];
  // PGN stored as "1. e4 e5 2. Nf3 Nc6"
  const tokens = pgn.trim().split(/\s+/);
  const moves: string[] = [];
  for (const t of tokens) {
    if (/^\d+\.$/.test(t)) continue;
    moves.push(t);
  }
  return moves;
}

function findKingSquare(chess: Chess, color: 'w' | 'b'): string | null {
  const board = chess.board();
  for (let r = 0; r < 8; r++) {
    for (let c = 0; c < 8; c++) {
      const p = board[r][c];
      if (p && p.type === 'k' && p.color === color) {
        const file = 'abcdefgh'[c];
        const rank = String(8 - r);
        return `${file}${rank}`;
      }
    }
  }
  return null;
}

function ensureAudioCtx(ref: React.MutableRefObject<AudioContext | null>): AudioContext | null {
  try {
    const Ctx = (window as any).AudioContext || (window as any).webkitAudioContext;
    if (!Ctx) return null;
    if (!ref.current) ref.current = new Ctx();
    const ctx = ref.current;
    if (!ctx) return null;
    if (ctx.state === 'suspended') { void ctx.resume().catch(() => {}); }
    return ctx;
  } catch {
    return null;
  }
}

function playTone(ref: React.MutableRefObject<AudioContext | null>, freq: number, durationMs = 90, type: OscillatorType = 'sine', volume = 0.04) {
  const ctx = ensureAudioCtx(ref);
  if (!ctx) return;
  try {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = type;
    osc.frequency.value = freq;
    gain.gain.value = volume;
    osc.connect(gain);
    gain.connect(ctx.destination);
    const now = ctx.currentTime;
    gain.gain.setValueAtTime(0.0001, now);
    gain.gain.exponentialRampToValueAtTime(volume, now + 0.01);
    gain.gain.exponentialRampToValueAtTime(0.0001, now + durationMs / 1000);
    osc.start(now);
    osc.stop(now + durationMs / 1000 + 0.02);
  } catch {}
}

function playMoveSound(ref: React.MutableRefObject<AudioContext | null>, capture = false, check = false) {
  if (check) {
    playTone(ref, 520, 90, 'triangle', 0.05);
    setTimeout(() => playTone(ref, 380, 120, 'triangle', 0.05), 70);
    return;
  }
  if (capture) {
    playTone(ref, 220, 90, 'square', 0.035);
    setTimeout(() => playTone(ref, 160, 90, 'square', 0.03), 60);
    return;
  }
  playTone(ref, 330, 70, 'sine', 0.035);
}

function playGameEndSound(ref: React.MutableRefObject<AudioContext | null>) {
  playTone(ref, 523, 120, 'sine', 0.04);
  setTimeout(() => playTone(ref, 392, 120, 'sine', 0.04), 120);
  setTimeout(() => playTone(ref, 330, 180, 'sine', 0.04), 240);
}

export default function App() {
  const [lang, setLang] = useState<Lang>('ru');
  const d = dict[lang];
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [games, setGames] = useState<Game[]>([]);
  const [game, setGame] = useState<Game | null>(null);
  const [screen, setScreen] = useState<'home' | 'game'>('home');

  // New game form
  const [mode, setMode] = useState<'ai' | 'pvp_link' | 'pvp_match'>('ai');
  const [tc, setTc] = useState<'classic' | 'rapid' | 'blitz'>('rapid');
  const [aiLevel, setAiLevel] = useState<'easy' | 'medium' | 'hard'>('medium');
  const [color, setColor] = useState<'random' | 'white' | 'black'>('random');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const [selectedSquare, setSelectedSquare] = useState<string | null>(null);
  const [legalTargets, setLegalTargets] = useState<string[]>([]);
  const [promoPending, setPromoPending] = useState<{from: string; to: string} | null>(null);
  const [moveDots, setMoveDots] = useState('.');

  const wsRef = useRef<WebSocket | null>(null);
  const pollRef = useRef<number | null>(null);
  const hbRef = useRef<number | null>(null);
  const prevFenRef = useRef<string | null>(null);
  const prevStatusRef = useRef<string | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);

  const queryGameId = useMemo(useQueryGameId, []);

  const myColor = useMemo(() => sideOf(game, user?.telegram_id ?? null), [game, user]);
  const chess = useMemo(() => {
    const c = new Chess();
    if (game?.fen) {
      try { c.load(game.fen); } catch { c.reset(); }
    }
    return c;
  }, [game?.fen]);

  const orientation = myColor === 'black' ? 'black' : 'white';

  const applyTelegramTheme = useCallback(() => {
    const tg = (window as any).Telegram?.WebApp;
    if (!tg) return;
    try {
      tg.ready();
      tg.expand();
      const tp = tg.themeParams || {};
      const root = document.documentElement;
      if (tp.bg_color) root.style.setProperty('--bg', tp.bg_color);
      if (tp.secondary_bg_color) { root.style.setProperty('--surface', tp.secondary_bg_color); root.style.setProperty('--surface-2', tp.secondary_bg_color); }
      if (tp.text_color) root.style.setProperty('--text', tp.text_color);
      if (tp.hint_color) root.style.setProperty('--muted', tp.hint_color);
      if (tp.button_color) root.style.setProperty('--accent', tp.button_color);
      if (tp.button_text_color) root.style.setProperty('--btn-text', tp.button_text_color);
      if (tp.section_separator_color) root.style.setProperty('--border', tp.section_separator_color);
    } catch {}
  }, []);

  const refreshGames = useCallback(async () => {
    try {
      const gs = await api.activeGames();
      setGames(gs);
    } catch (e: any) {
      // ignore transient
    }
  }, []);

  const loadGame = useCallback(async (id: string) => {
    const g = await api.getGame(id);
    setGame(g);
    setScreen('game');
    setSelectedSquare(null);
    setLegalTargets([]);
  }, []);

  const bootstrap = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      applyTelegramTheme();
      const initData = getInitData();
      if (!initData) {
        // Browser dev fallback: allow UI to render but API will fail without initData.
        // We show a helpful message.
        setError(lang === 'ru'
          ? 'Откройте Mini App внутри Telegram (initData не найден). Для локальной проверки можно использовать Telegram WebApp debug или прокси.'
          : 'Open this Mini App inside Telegram (initData not found). For local testing use Telegram WebApp debug or a proxy.');
        setLoading(false);
        return;
      }
      const auth = await api.auth();
      setUser(auth.user);
      setLang((auth.user.language as Lang) || 'ru');
      await refreshGames();
      if (queryGameId) {
        try { await loadGame(queryGameId); } catch (e: any) { setError(e.message); }
      }
    } catch (e: any) {
      setError(e.message || String(e));
    } finally {
      setLoading(false);
    }
  }, [applyTelegramTheme, lang, loadGame, queryGameId, refreshGames]);

  useEffect(() => { bootstrap(); }, []); // eslint-disable-line

  // Sounds: move/check/capture and game end
  useEffect(() => {
    if (!game?.fen) return;
    const prevFen = prevFenRef.current;
    const prevStatus = prevStatusRef.current;

    if (prevFen && prevFen !== game.fen) {
      try {
        const c = new Chess();
        c.load(game.fen);
        // detect capture by comparing piece counts
        const countPieces = (fen: string) => (fen.split(' ')[0].match(/[pnbrqkPNBRQK]/g) || []).length;
        const capture = countPieces(game.fen) < countPieces(prevFen);
        const check = c.inCheck();
        playMoveSound(audioCtxRef, capture, check);
      } catch {
        playMoveSound(audioCtxRef, false, false);
      }
    }

    if (prevStatus && prevStatus !== 'finished' && game.status === 'finished') {
      playGameEndSound(audioCtxRef);
    }

    prevFenRef.current = game.fen;
    prevStatusRef.current = game.status;
  }, [game?.fen, game?.status]);

  // WebSocket for active game
  useEffect(() => {
    if (!game?.id || screen !== 'game') return;
    // close previous
    if (wsRef.current) { try { wsRef.current.close(); } catch {} wsRef.current = null; }
    const ws = new WebSocket(wsUrl(game.id));
    wsRef.current = ws;
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === 'game_update' && msg.game) {
          setGame((prev: any) => ({ ...(prev || {}), ...msg.game }));
          // if game becomes active from waiting, refresh
          refreshGames();
        } else if (msg.type === 'clock') {
          setGame((prev: any) => prev ? ({ ...prev, white_time_ms: msg.white_time_ms, black_time_ms: msg.black_time_ms, turn: msg.turn }) : prev);
        } else if (msg.type === 'game_over') {
          // reload full game
          loadGame(game.id).catch(() => {});
          refreshGames();
        }
      } catch {}
    };
    ws.onopen = () => {
      try { ws.send(JSON.stringify({ type: 'ping' })); } catch {}
    };
    return () => { try { ws.close(); } catch {} };
  }, [game?.id, screen, loadGame, refreshGames]);

  // Polling fallback (in case WS is unavailable)
  useEffect(() => {
    if (!game?.id || screen !== 'game') return;
    const tick = async () => {
      try {
        const g = await api.getGame(game.id);
        setGame(g);
      } catch {}
    };
    pollRef.current = window.setInterval(tick, 2500);
    return () => { if (pollRef.current) window.clearInterval(pollRef.current); };
  }, [game?.id, screen]);

  // Heartbeat presence
  useEffect(() => {
    if (!game?.id || screen !== 'game' || !user) return;
    const send = async () => { try { await api.heartbeat(game.id); } catch {} };
    send();
    hbRef.current = window.setInterval(send, 15000);
    return () => { if (hbRef.current) window.clearInterval(hbRef.current); };
  }, [game?.id, screen, user]);

  // Animated dots for pending move
  useEffect(() => {
    if (!busy) { setMoveDots('.'); return; }
    const id = window.setInterval(() => {
      setMoveDots((prev) => (prev.length >= 3 ? '.' : prev + '.'));
    }, 350);
    return () => window.clearInterval(id);
  }, [busy]);

  // Local clock tick for smooth display (server is source of truth). Disabled for AI games.
  useEffect(() => {
    if (!game || game.status !== 'active' || !game.last_move_at || game.mode === 'ai') return;
    const id = window.setInterval(() => {
      setGame((prev: any) => {
        if (!prev || prev.status !== 'active' || !prev.last_move_at || prev.mode === 'ai') return prev;
        // We don't know exact server elapsed since last sync; just decrement running side by 1s visually.
        const turn = prev.turn;
        if (turn === 'white') return { ...prev, white_time_ms: Math.max(0, prev.white_time_ms - 1000) };
        return { ...prev, black_time_ms: Math.max(0, prev.black_time_ms - 1000) };
      });
    }, 1000);
    return () => window.clearInterval(id);
  }, [game?.status, game?.last_move_at, game?.turn, game?.mode]);

  const onCreate = async () => {
    setBusy(true); setError(null); setNotice(null);
    try {
      let g: Game;
      if (mode === 'pvp_match') {
        g = await api.matchmakingJoin({ mode: 'pvp_match', time_control: tc, color });
      } else if (mode === 'ai') {
        g = await api.createGame({ mode: 'ai', time_control: tc, ai_level: aiLevel, color });
      } else {
        g = await api.createGame({ mode: 'pvp_link', time_control: tc, color });
      }
      setGame(g);
      setScreen('game');
      await refreshGames();
      if (mode === 'pvp_link') {
        const link = `https://t.me/${(import.meta as any).env?.VITE_BOT_USERNAME || 'DuuChess_bot'}?start=duel_${g.id}`;
        setNotice(link);
      }
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  const openGame = async (g: Game) => {
    setBusy(true); setError(null);
    try {
      // join if waiting and not participant
      let gg = g;
      const uid = user?.telegram_id;
      const isParticipant = uid && (g.white_id === uid || g.black_id === uid);
      if (!isParticipant && g.status === 'waiting' && g.mode === 'pvp_link') {
        gg = await api.joinGame(g.id);
      } else {
        gg = await api.getGame(g.id);
      }
      setGame(gg);
      setScreen('game');
    } catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  };

  const doMove = async (from: string, to: string, promotion?: string) => {
    if (!game) return;
    setBusy(true); setError(null);
    const prevGame = game;

    // Optimistic local move (feel instant)
    try {
      const local = new Chess(game.fen);
      const localMove = local.move({ from: from as any, to: to as any, promotion: (promotion || 'q') as any });
      if (localMove) {
        setGame((g: any) => g ? ({ ...g, fen: local.fen(), turn: local.turn() === 'w' ? 'white' : 'black', last_move_uci: from + to + (promotion || '') }) : g);
      }
    } catch {}

    try {
      const res = await api.move(game.id, { from, to, promotion });
      setGame((prev: any) => ({ ...(prev || {}), ...(res.game || {}) }));
      setSelectedSquare(null);
      setLegalTargets([]);
      // don't block UI on refreshing list
      void refreshGames();
    } catch (e: any) {
      setGame(prevGame);
      setError(e.message);
      // reload state
      try { const g = await api.getGame(game.id); setGame(g); } catch {}
    } finally {
      setBusy(false);
    }
  };

  const onSquareClick = (square: string) => {
    if (!game || game.status !== 'active' || !myColor) return;
    if (game.turn !== myColor) return;
    const piece = chess.get(square as Square);

    // If clicking a legal target, move
    if (selectedSquare && legalTargets.includes(square)) {
      const moving = chess.get(selectedSquare as Square);
      const isPromo = moving?.type === 'p' && ((moving.color === 'w' && square[1] === '8') || (moving.color === 'b' && square[1] === '1'));
      if (isPromo) {
        setPromoPending({ from: selectedSquare, to: square });
        return;
      }
      void doMove(selectedSquare, square);
      return;
    }

    // Select own piece
    if (piece && ((piece.color === 'w' && myColor === 'white') || (piece.color === 'b' && myColor === 'black'))) {
      setSelectedSquare(square);
      const moves = chess.moves({ square: square as Square, verbose: true }) as any[];
      setLegalTargets(moves.map(m => m.to));
      return;
    }

    // Deselect
    setSelectedSquare(null);
    setLegalTargets([]);
  };

  const onDrop = (sourceSquare: string, targetSquare: string) => {
    if (!game || game.status !== 'active' || !myColor) return false;
    if (game.turn !== myColor) return false;
    const moving = chess.get(sourceSquare as Square);
    const isPromo = moving?.type === 'p' && ((moving.color === 'w' && targetSquare[1] === '8') || (moving.color === 'b' && targetSquare[1] === '1'));
    if (isPromo) {
      setPromoPending({ from: sourceSquare, to: targetSquare });
      return false;
    }
    void doMove(sourceSquare, targetSquare);
    return true; // optimistic; server will confirm
  };

  const resign = async () => {
    if (!game) return;
    if (!confirm(d.confirmResign)) return;
    setBusy(true);
    try { const g = await api.resign(game.id); setGame(g); await refreshGames(); }
    catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  };
  const draw = async () => {
    if (!game) return;
    if (!confirm(d.confirmDraw)) return;
    setBusy(true);
    try { const g = await api.draw(game.id); setGame(g); await refreshGames(); }
    catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  };
  const postpone = async () => {
    if (!game) return;
    setBusy(true);
    try {
      const g = await api.postpone(game.id);
      setGame(g);
      setNotice(lang === 'ru' ? 'Партия отложена. Вернуться можно через /games.' : 'Game postponed. You can return via /games.');
      await refreshGames();
      setScreen('home');
    } catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  };

  const copyLink = async () => {
    if (!game) return;
    const link = `https://t.me/${(import.meta as any).env?.VITE_BOT_USERNAME || 'DuuChess_bot'}?start=duel_${game.id}`;
    try { await navigator.clipboard.writeText(link); setNotice(d.linkCopied); }
    catch { setNotice(link); }
  };

  const switchLang = async (next: Lang) => {
    setLang(next);
    try { await api.setLanguage(next); } catch {}
  };

  const customSquareStyles: Record<string, React.CSSProperties> = {};
  // highlight last move (prefer server-provided UCI; fallback to local history)
  const lastUci = (game?.last_move_uci as string | undefined) || undefined;
  if (lastUci && lastUci.length >= 4) {
    const from = lastUci.slice(0, 2);
    const to = lastUci.slice(2, 4);
    customSquareStyles[from] = { ...(customSquareStyles[from] || {}), backgroundColor: 'rgba(246, 246, 105, 0.45)' };
    customSquareStyles[to] = { ...(customSquareStyles[to] || {}), backgroundColor: 'rgba(246, 246, 105, 0.45)' };
  } else {
    const history = chess.history({ verbose: true }) as any[];
    const last = history[history.length - 1];
    if (last) {
      customSquareStyles[last.from] = { ...(customSquareStyles[last.from] || {}), backgroundColor: 'rgba(246, 246, 105, 0.45)' };
      customSquareStyles[last.to] = { ...(customSquareStyles[last.to] || {}), backgroundColor: 'rgba(246, 246, 105, 0.45)' };
    }
  }

  // selected square + legal targets
  if (selectedSquare) {
    customSquareStyles[selectedSquare] = { ...(customSquareStyles[selectedSquare] || {}), backgroundColor: 'rgba(255, 255, 0, 0.35)' };
  }
  for (const sq of legalTargets) {
    const hasPiece = !!chess.get(sq as Square);
    customSquareStyles[sq] = {
      ...(customSquareStyles[sq] || {}),
      background: hasPiece
        ? 'radial-gradient(circle, rgba(0,0,0,0.18) 62%, transparent 64%)'
        : 'radial-gradient(circle, rgba(0,0,0,0.18) 18%, transparent 20%)',
      borderRadius: hasPiece ? '0' : undefined,
    };
  }

  // check highlight (king in red)
  if (chess.inCheck()) {
    const turnColor = chess.turn(); // 'w' | 'b' side in check
    const kingSq = findKingSquare(chess, turnColor);
    if (kingSq) {
      customSquareStyles[kingSq] = {
        ...(customSquareStyles[kingSq] || {}),
        backgroundColor: 'rgba(235, 87, 87, 0.72)',
        boxShadow: 'inset 0 0 0 2px rgba(180,40,40,0.55)',
      };
    }
  }

  const moves = useMemo(() => parseMoves(game?.pgn || ''), [game?.pgn]);

  const topName = orientation === 'white'
    ? (game?.black_id ? `ID ${game.black_id}` : (game?.ai_level ? `AI (${game.ai_level})` : d.waitingOpponent))
    : (game?.white_id ? `ID ${game.white_id}` : (game?.ai_level ? `AI (${game.ai_level})` : d.waitingOpponent));
  const bottomName = orientation === 'white'
    ? (game?.white_id ? `ID ${game.white_id}${user?.telegram_id === game.white_id ? ' (you)' : ''}` : (game?.ai_level ? `AI (${game.ai_level})` : '—'))
    : (game?.black_id ? `ID ${game.black_id}${user?.telegram_id === game.black_id ? ' (you)' : ''}` : (game?.ai_level ? `AI (${game.ai_level})` : '—'));

  const whiteActive = game?.status === 'active' && game?.turn === 'white';
  const blackActive = game?.status === 'active' && game?.turn === 'black';
  const topClock = orientation === 'white' ? game?.black_time_ms ?? 0 : game?.white_time_ms ?? 0;
  const bottomClock = orientation === 'white' ? game?.white_time_ms ?? 0 : game?.black_time_ms ?? 0;
  const topActive = orientation === 'white' ? blackActive : whiteActive;
  const bottomActive = orientation === 'white' ? whiteActive : blackActive;

  return (
    <div className="app">
      <div className="header">
        <div>
          <div className="brand">♟️ {d.appTitle}</div>
          <div className="subtle">{user ? `${user.first_name || ''} ${user.username ? '@' + user.username : ''}`.trim() : ''}</div>
        </div>
        <div className="row">
          <button className={`btn small ${lang === 'ru' ? 'primary' : ''}`} onClick={() => switchLang('ru')}>RU</button>
          <button className={`btn small ${lang === 'en' ? 'primary' : ''}`} onClick={() => switchLang('en')}>EN</button>
        </div>
      </div>

      {error && <div className="error" style={{ marginBottom: 12 }}>{error}</div>}
      {notice && <div className="notice" style={{ marginBottom: 12, wordBreak: 'break-word' }}>{notice}</div>}
      {loading && <div className="card section">{d.loading}</div>}

      {!loading && screen === 'home' && (
        <>
          <div className="card section">
            <h2>{d.newGame}</h2>
            <div className="grid2">
              <div className="field">
                <label className="label">Mode</label>
                <select className="input" value={mode} onChange={e => setMode(e.target.value as any)}>
                  <option value="ai">{d.playAI}</option>
                  <option value="pvp_link">{d.inviteFriend}</option>
                  <option value="pvp_match">{d.matchmaking}</option>
                </select>
              </div>
              <div className="field">
                <label className="label">{d.status === 'Статус' ? 'Контроль времени' : 'Time control'}</label>
                <select className="input" value={tc} onChange={e => setTc(e.target.value as any)}>
                  <option value="classic">{d.classic} (15+10)</option>
                  <option value="rapid">{d.rapid} (10+5)</option>
                  <option value="blitz">{d.blitz} (3+2)</option>
                </select>
              </div>
              {mode === 'ai' && (
                <div className="field">
                  <label className="label">AI</label>
                  <select className="input" value={aiLevel} onChange={e => setAiLevel(e.target.value as any)}>
                    <option value="easy">{d.easy}</option>
                    <option value="medium">{d.medium}</option>
                    <option value="hard">{d.hard}</option>
                  </select>
                </div>
              )}
              <div className="field">
                <label className="label">{d.color}</label>
                <select className="input" value={color} onChange={e => setColor(e.target.value as any)}>
                  <option value="random">{d.random}</option>
                  <option value="white">{d.white}</option>
                  <option value="black">{d.black}</option>
                </select>
              </div>
            </div>
            <div className="row">
              <button className="btn primary" onClick={onCreate} disabled={busy}>{d.create}</button>
              <button className="btn" onClick={refreshGames} disabled={busy}>Refresh</button>
            </div>
            {mode === 'pvp_link' && notice && (
              <div className="spacer" />
            )}
          </div>

          <div className="card section">
            <h2>{d.activeGames}</h2>
            {games.length === 0 ? (
              <div className="subtle">{d.noActiveGames}</div>
            ) : (
              <div className="list">
                {games.map(g => (
                  <div className="list-item" key={g.id}>
                    <div>
                      <div><strong>{g.time_control}</strong> • {g.mode}{g.ai_level ? ` (${g.ai_level})` : ''}</div>
                      <div className="meta">{g.status} • {g.id.slice(0, 8)} • {g.turn} to move</div>
                    </div>
                    <button className="btn small" onClick={() => openGame(g)}>{d.continue}</button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}

      {!loading && screen === 'game' && game && (
        <div className="game-layout">
          <div className="card board-wrap">
            <div className="board-top">
              <div className="player-name">{topName}</div>
              {game.mode !== 'ai' && <div className={`clock ${topActive ? 'active' : ''} ${topClock < 30000 ? 'low' : ''}`}>{fmtTime(topClock)}</div>}
            </div>

            <div style={{ width: '100%', maxWidth: 560, margin: '0 auto' }}>
              <Chessboard
                id="duchess-board"
                position={game.fen}
                onPieceDrop={onDrop}
                onSquareClick={onSquareClick}
                boardOrientation={orientation}
                arePiecesDraggable={game.status === 'active' && !!myColor && game.turn === myColor && !busy}
                customSquareStyles={customSquareStyles}
                customBoardStyle={{ borderRadius: '8px', boxShadow: '0 2px 10px rgba(0,0,0,0.08)' }}
                customDarkSquareStyle={{ backgroundColor: 'var(--board-dark)' }}
                customLightSquareStyle={{ backgroundColor: 'var(--board-light)' }}
                animationDuration={150}
              />
            </div>

            <div className="board-bottom">
              <div className="player-name">{bottomName}</div>
              {game.mode !== 'ai' && <div className={`clock ${bottomActive ? 'active' : ''} ${bottomClock < 30000 ? 'low' : ''}`}>{fmtTime(bottomClock)}</div>}
            </div>

            <div className="status-line">
              <strong>{statusText(game, lang, myColor)}</strong>
              {busy && game.status === 'active' && <span> ? {d.makingMove}{moveDots}</span>}
              {game.draw_offer_by && game.status === 'active' && (
                <span> — {game.draw_offer_by === user?.telegram_id ? (lang === 'ru' ? 'вы предложили ничью' : 'you offered a draw') : d.drawOffered}</span>
              )}
            </div>

            {promoPending && (
              <div className="notice" style={{ marginTop: 10 }}>
                <div style={{ marginBottom: 8 }}>{d.promo}:</div>
                <div className="row">
                  {['q','r','b','n'].map(p => (
                    <button key={p} className="btn small" onClick={() => { const m = promoPending; setPromoPending(null); if (m) void doMove(m.from, m.to, p); }}>{p.toUpperCase()}</button>
                  ))}
                  <button className="btn small" onClick={() => setPromoPending(null)}>{d.cancel}</button>
                </div>
              </div>
            )}
          </div>

          <div className="card side-panel">
            <div className="row" style={{ justifyContent: 'space-between', marginBottom: 8 }}>
              <h2 style={{ margin: 0 }}>{d.moves}</h2>
              <span className="pill">{game.time_control}</span>
            </div>
            <div className="moves">
              <div className="moves-grid">
                {Array.from({ length: Math.ceil(moves.length / 2) }).map((_, i) => (
                  <React.Fragment key={i}>
                    <div className="no">{i + 1}.</div>
                    <div>{moves[i * 2] || ''}</div>
                    <div>{moves[i * 2 + 1] || ''}</div>
                  </React.Fragment>
                ))}
              </div>
            </div>

            <div className="footer-actions">
              <button className="btn small" onClick={() => { setScreen('home'); refreshGames(); loadGame(game.id).catch(()=>{}); setScreen('home'); }}>{d.back}</button>
              {game.mode === 'pvp_link' && game.status === 'waiting' && (
                <button className="btn small" onClick={copyLink}>{d.copyLink}</button>
              )}
              {game.status === 'active' && game.time_control !== 'blitz' && (
                <button className="btn small" onClick={postpone} disabled={busy}>{d.postpone}</button>
              )}
              {game.status === 'active' && (
                <>
                  <button className="btn small" onClick={draw} disabled={busy}>
                    {game.draw_offer_by && game.draw_offer_by !== user?.telegram_id ? d.acceptDraw : d.offerDraw}
                  </button>
                  <button className="btn small danger" onClick={resign} disabled={busy}>{d.resign}</button>
                </>
              )}
            </div>

            <div className="spacer" />
            <div className="small-muted">Game ID: {game.id}</div>
            {myColor && <div className="small-muted">{myColor === 'white' ? d.youPlayWhite : d.youPlayBlack}</div>}
            {game.status === 'waiting' && game.mode === 'pvp_link' && (
              <div className="small-muted" style={{ marginTop: 8, wordBreak: 'break-all' }}>
                Link: {`https://t.me/${(import.meta as any).env?.VITE_BOT_USERNAME || 'DuuChess_bot'}?start=duel_${game.id}`}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
