from __future__ import annotations

import base64
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, StrictInt

# Ensure src/ sibling modules are importable however the server is invoked
sys.path.insert(0, str(Path(__file__).parent))
from recogniser import FaceRecogniser, FaceIndex
from database import CharacterDB
import accuracy
import calibration
import config_store
import eval_store
import match_policy
import actor_credits
import api_routes
import key_check
import keystore
import privacy
import recall
import story_roles
import spoiler
import timeline
import subtitle_context
from show_jobs import ShowSetupRunner
from fastapi.responses import RedirectResponse
from static_files import NoCacheStaticFiles

_ROOT = Path(__file__).parent.parent
_DATA_DIR = _ROOT / "data"
_DB_PATH = _DATA_DIR / "goldfish-brain.db"
_ENV_PATH = _ROOT / ".env"
_CONFIG_PATH = _DATA_DIR / "config.json"
_CAPTURE_LOG_DIR = Path.home() / 'Library/Logs/GoldfishBrain'
_UI_DIR = Path(__file__).parent / "ui"
_MODEL_NAME = "buffalo_l"
_SIMILARITY_THRESHOLD = 0.5
# Real Netflix frames score lower than clean photos: a face between this and the threshold is shown as a
# clearly hedged "possible match" (name and actor only, no story). Set to 0 (or >= threshold) to turn it off.
_POSSIBLE_MIN = float(os.environ.get("GOLDFISHBRAIN_POSSIBLE_MIN", "0.40"))
# A face is matched only if its best score is at least this far above the runner-up
# (else it is "not sure", never a coin-flip name). Measured, see docs/ACCURACY.md.
try:
    _MIN_MARGIN = float(os.environ.get("GOLDFISHBRAIN_MIN_MARGIN", "0.0"))
except ValueError:
    _MIN_MARGIN = 0.0
_MIN_DET_SCORE = 0.5      # ignore very low-quality detections (blurry/partial faces)


# ------------------------------------------------------------------
# Pydantic schemas
# ------------------------------------------------------------------

class IdentifyRequest(BaseModel):
    image: str          # base64-encoded PNG/JPEG
    show_id: str
    season: int
    episode: int
    progress: Optional[float] = None     # 0..1 share of the episode played so far
    playback: Optional[timeline.Playback] = None


class LoadShowRequest(BaseModel):
    show_id: str


class ConfirmMatchRequest(BaseModel):
    show_id: str
    character_id: str
    season: StrictInt = Field(ge=1)
    episode: StrictInt = Field(ge=1)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    playback: Optional[timeline.Playback] = None


# ------------------------------------------------------------------
# Application state
# ------------------------------------------------------------------

recogniser: FaceRecogniser
db: CharacterDB
indexes: dict[str, FaceIndex] = {}   # show_id → loaded FaceIndex


# ------------------------------------------------------------------
# Lifespan (startup / shutdown)
# ------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    global recogniser, db

    keystore.export_to_environ(_ENV_PATH)    # Keychain keys -> os.environ
    recogniser = FaceRecogniser(model_name=_MODEL_NAME)
    db = CharacterDB(db_path=_DB_PATH)
    stale = db.fail_stale_ingests()      # a crashed setup must not look usable
    if stale:
        print(f"[Goldfish Brain] marked {stale} unfinished show setup(s) as failed")

    for show in db.get_all_shows():
        if show["status"] != "ready":
            continue
        index_path = _DATA_DIR / "shows" / show["show_id"] / "embeddings.faiss"
        if index_path.exists():
            idx = FaceIndex()
            idx.load(index_path)
            indexes[show["show_id"]] = idx

    def _poster_backfill():
        try:
            k = keystore.get_key("TMDB_API_KEY", _ENV_PATH)
            if k:
                api_routes.backfill_posters(db, api_routes.default_tmdb_get, k)
        except Exception:
            pass          # best-effort; also fires harmlessly if the server shut down first

    def _credits_backfill():
        try:
            k = keystore.get_key("TMDB_API_KEY", _ENV_PATH)
            if k:
                actor_credits.backfill_actor_ids(db, api_routes.default_tmdb_get, k)
                actor_credits.fill_credits(db, api_routes.default_tmdb_get, k)
        except Exception:
            pass          # best-effort; "Also in" just stays empty

    import threading as _t
    _t.Thread(target=_credits_backfill, daemon=True, name="CreditsBackfill").start()
    _t.Thread(target=_poster_backfill, daemon=True, name="PosterBackfill").start()

    print("Goldfish Brain server ready")
    yield
    db.close()


# ------------------------------------------------------------------
# App + CORS
# ------------------------------------------------------------------

app = FastAPI(title="Goldfish Brain", lifespan=lifespan)


# ------------------------------------------------------------------
# Web UI + /api (first run, keys, add-a-show, library, settings)
# ------------------------------------------------------------------

def _on_show_ready(show_id: str) -> None:
    """A setup job finished ingesting: make the new show identifiable now."""
    index_path = _DATA_DIR / "shows" / show_id / "embeddings.faiss"
    if index_path.exists():
        idx = FaceIndex()
        idx.load(index_path)
        indexes[show_id] = idx


def _on_show_deleted(show_id: str) -> None:
    indexes.pop(show_id, None)


def _key_env() -> dict:
    out = {}
    for name in keystore.KEYS:
        value = keystore.get_key(name, _ENV_PATH)
        if value:
            out[name] = value
    return out


_runner = ShowSetupRunner(db_path=_DB_PATH, project_root=_ROOT,
                          env_provider=_key_env, on_ready=_on_show_ready)

api_routes.install(app, api_routes.ApiDeps(
    config_path=_CONFIG_PATH, env_path=_ENV_PATH,
    get_db=lambda: db, keystore=keystore, key_check=key_check,
    runner=_runner, tmdb_get=api_routes.default_tmdb_get,
    permissions=api_routes.cached(api_routes.default_permissions, ttl=10),
    data_dir=_DATA_DIR, eval_data_dir=lambda: _DATA_DIR,
    capture_log_dir=_CAPTURE_LOG_DIR,
    on_show_deleted=_on_show_deleted,
))

if _UI_DIR.exists():
    app.mount("/ui", NoCacheStaticFiles(directory=str(_UI_DIR), html=True), name="ui")


@app.get("/", include_in_schema=False)
def _root():
    return RedirectResponse("/ui/")


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _decode_image(b64: str) -> np.ndarray:
    raw = base64.b64decode(b64)
    arr = np.frombuffer(raw, dtype=np.uint8)
    image = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("cv2 could not decode image bytes")
    return image


def _save_last_capture(b64: str, image: np.ndarray, data_dir: Optional[Path] = None) -> None:
    """Retain a local feedback frame only after explicit debug-retention opt-in. Never raises."""
    try:
        raw = base64.b64decode(b64)
        if raw[:2] != b"\xff\xd8":                       # not a JPEG (e.g. PNG): re-encode
            ok, buf = cv2.imencode(".jpg", image)
            if not ok:
                return
            raw = buf.tobytes()
        folder = Path(data_dir) if data_dir else _DATA_DIR
        privacy.save_capture(folder, _CONFIG_PATH, raw)
    except Exception:
        pass


def _arc_shows_presence(arc: Optional[dict]) -> bool:
    """True if a per-episode arc row proves the character has appeared."""
    if not arc:
        return False
    status = (arc.get("status") or "unknown").strip().lower()
    return status != "unknown" or bool((arc.get("current_arc") or "").strip())


def _passes_spoiler_shield(char: dict, season: int, episode: int,
                           arc: Optional[dict] = None) -> bool:
    """Return True if the character has already been introduced by this point.

    Uses first_season / first_episode. When the first appearance is unknown
    (never derived), the character is shown only if a per-episode arc row at
    or before the current episode proves they have appeared. Unknown used to
    mean "show", which leaked characters the viewer had not met yet.
    """
    first_season = char.get("first_season")
    first_episode = char.get("first_episode")
    if first_season is None:
        return _arc_shows_presence(arc)
    if first_season < season:
        return True
    if first_season == season and (first_episode is None or first_episode <= episode):
        return True
    return False


def _visibility(char: dict, season: int, episode: int, arc: Optional[dict]) -> str:
    """'full' | 'limited' | 'hidden'.

    hidden  - first appearance is known and still ahead of the viewer.
    limited - first appearance unknown and no arc data (the show has no
              character notes yet): identify them, but show no story details.
    full    - safe to show everything we have.
    """
    if char.get("first_season") is None:
        return "full" if _arc_shows_presence(arc) else "limited"
    return "full" if _passes_spoiler_shield(char, season, episode, arc=arc) else "hidden"


def _limited_result(char: dict, confidence: float) -> dict:
    """Name / actor / role only: nothing that could spoil the story."""
    out = _build_character_result(char, confidence, None)
    for key in ("status", "arc_type", "first_seen_season", "first_seen_episode",
                "last_seen_season", "last_seen_episode", "relationship_summary",
                "current_arc", "last_seen_description"):
        out[key] = None
    out["limited"] = True
    return out


_REVEAL_AT = 0.9    # share of an episode that must be played before its own notes show


def _pick_arc(db, character_id: str, season: int, episode: int, progress):
    """(arc_row, "start"|"end"). Notes are written per episode, so early in an
    episode they may describe events from later in it. Until `_REVEAL_AT` of the
    episode has played (or if the playback position is unknown) show the state at
    the END of the PREVIOUS episode; afterwards this episode's notes."""
    if progress is not None and progress >= _REVEAL_AT:
        return db.get_character_arc_at_or_before(character_id, season, episode), "end"
    return db.get_character_arc_at_or_before(character_id, season, episode - 1), "start"


def _dedupe_and_rank(results: list[dict]) -> list[dict]:
    """One row per character (best confidence), most confident first, so the
    popup headlines the best match rather than the first face detected."""
    best: dict[str, dict] = {}
    for r in results:
        cur = best.get(r["character_id"])
        if cur is None or r["confidence"] > cur["confidence"]:
            best[r["character_id"]] = r
    return sorted(best.values(), key=lambda r: r["confidence"], reverse=True)


_assign_one_to_one = match_policy.assign_one_to_one


def _build_character_result(char: dict, confidence: float,
                             arc: Optional[dict] = None) -> dict:
    # Arc fields come only from per-episode rows (get_character_arc_at_or_before,
    # never future episodes). The character-level columns hold whole-show
    # end-state — falling back to them leaks spoilers into the overlay.
    arc = arc or {}
    return {
        "character_id":         char["character_id"],
        "name":                 char["character_name"],
        "actor":                char["actor_name"],
        "role":                 char["role"],
        "confidence":           round(confidence, 4),
        "status":               arc.get("status"),
        "arc_type":             arc.get("arc_type"),
        "first_seen_season":    char["first_season"],
        "first_seen_episode":   char["first_episode"],
        # last-seen = episode of the arc row being shown, not the character's
        # final appearance in the whole show (which spoils their longevity)
        "last_seen_season":     arc.get("season"),
        "last_seen_episode":    arc.get("episode"),
        "relationship_summary": char["relationship_summary"],
        "current_arc":          arc.get("current_arc"),
        "last_seen_description":arc.get("last_seen_description"),
        "importance_rank":      char["importance_rank"],
    }


# ------------------------------------------------------------------
# Routes
# ------------------------------------------------------------------

@app.get("/health")
def health():
    return {
        "status": "ok",
        "loaded_shows": list(indexes.keys()),
        "model": _MODEL_NAME,
    }


@app.post("/api/confirm-match")
def confirm_match(req: ConfirmMatchRequest):
    """One manual identity confirmation, with prior-episode story rules unchanged.

    No capture, recognition, persistent trust, training, or database writes.
    The original similarity is retained; the user confirmed identity, not a higher score.
    """
    char = db.get_character(req.character_id)
    if char is None or char['show_id'] != req.show_id:
        raise HTTPException(404, 'Character not found in this show')
    arc, as_of = _pick_arc(db, req.character_id, req.season, req.episode, None)
    visibility = _visibility(char, req.season, req.episode, arc)
    timed = timeline.context(db, req.show_id, req.season, req.episode, req.playback)
    if visibility == 'hidden' and req.character_id not in timed['introduced']:
        raise HTTPException(403, 'Story details are hidden at this viewing position')
    if visibility == 'limited' and req.character_id not in timed['introduced']:
        result = _limited_result(char, req.confidence)
    else:
        result = _build_character_result(char, req.confidence, arc)
        notes = recall.saved_notes_for_character(db, char, req.season, req.episode)
        result['relationship_summary'] = None   # untimed biographies never become a confirmation fallback
        result['current_arc'] = notes.get('current_arc') if notes else None
        result['last_seen_description'] = notes.get('last_seen_description') if notes else None
        result['saved_notes'] = notes
        result['recall'] = recall.for_character(db, char, req.season, req.episode)
        result['story_role'] = story_roles.for_character(db, char, req.season, req.episode)
        result['limited'] = False
        result['as_of'] = as_of
        _attach_timed_story(result, char, req.season, req.episode, req.playback, timed)
    show = db.get_show(req.show_id) or {}
    result['also_in'] = actor_credits.cached_also_in(db, char, show.get('tmdb_id'))
    result['identity_confirmed'] = True
    result['possible'] = False
    return result


def _attach_timed_story(result, char, season, episode, playback, ctx):
    past, _ = _pick_arc(db, char['character_id'], season, episode, None)
    if not spoiler.is_met(char, season, episode, past, None):
        for field in ('status','arc_type','first_seen_season','first_seen_episode','last_seen_season','last_seen_episode'):
            result[field] = None
        for field in ('saved_notes','recall','story_role','relationship_summary','current_arc','last_seen_description'):
            result[field] = None
    result['timeline'] = timeline.for_card(ctx, char['character_id'], season, episode)
    cfg = config_store.read_config(_CONFIG_PATH)
    if cfg.get('subtitle_context') is True:
        result['subtitle_note'] = subtitle_context.card_notes(db, char, season, episode, playback, ctx)
    if result.get('saved_notes') is None and not result.get('subtitle_note') and not result['timeline']['events']:
        result['notes_status'] = 'No supported story note is available at this playback position yet.'


def _observed_caption(req):
    """Local text only; never let caption retention break identification."""
    try:
        with config_store.locked_config():
            cfg = config_store.read_config(_CONFIG_PATH)
            if (req.playback is not None and cfg.get('subtitle_epoch') == req.playback.context_epoch
                    and subtitle_context.enabled_for(cfg, req.show_id, req.season, req.episode)):
                subtitle_context.observe(db, req.show_id, req.season, req.episode, req.playback)
    except Exception:
        pass


@app.post("/identify")
def identify(req: IdentifyRequest):
    try:
        image = _decode_image(req.image)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid image: {exc}")
    _save_last_capture(req.image, image)

    if req.show_id not in indexes:
        raise HTTPException(
            status_code=404,
            detail=f"Show '{req.show_id}' is not loaded. Call /load-show first.",
        )

    index = indexes[req.show_id]
    _observed_caption(req)
    timed = timeline.context(db, req.show_id, req.season, req.episode, req.playback)
    show_row = db.get_show(req.show_id) or {}
    show_tmdb_id = show_row.get("tmdb_id")
    face_detections = recogniser.detect_faces(image)
    total_faces = len(face_detections)

    characters: list[dict] = []
    any_face_attempted = False
    hidden_by_shield = 0

    face_hits: list[list[tuple[str, float]]] = []
    face_top: list = []        # each face's best raw match (character_id, score), before any cut-off
    face_log: list[dict] = []
    eval_faces, face_indices = [], []
    for detection_i, (_crop, _bbox, face) in enumerate(face_detections):
        eval_faces.append({"bbox": [float(v) for v in _bbox] if _bbox is not None else None,
                           "detector_confidence": float(getattr(face, "det_score", 1.0)),
                           "candidates": [], "eligible": False, "assigned_character_id": None,
                           "displayed_character_id": None})
        if getattr(face, "det_score", 1.0) < _MIN_DET_SCORE:
            continue
        embedding = recogniser.get_embedding(image, face)
        if embedding is None:
            continue

        any_face_attempted = True
        _aug_gallery = (_DATA_DIR / "shows" / req.show_id / "gallery_aug.flag").exists()
        matches = index.search(embedding, top_k=5)

        # Keep only confident hits, and only when the best one clearly beats the runner-up
        top1 = matches[0][1] if matches else 0.0
        top2 = matches[1][1] if len(matches) > 1 else 0.0
        margin = top1 - top2
        hits = match_policy.candidates(matches, _SIMILARITY_THRESHOLD, _MIN_MARGIN)
        eval_faces[detection_i].update(candidates=[{"character_id": cid, "score": float(score)} for cid, score in matches],
                                       eligible=True)
        face_indices.append(detection_i)
        face_hits.append(hits)
        face_top.append(matches[0] if matches else None)
        face_log.append({"score": round(float(top1), 4), "margin": round(float(margin), 4),
                         "p_correct": None if _aug_gallery else calibration.calibrated_confidence(top1, margin),
                         "face_h": accuracy.face_height(_bbox), "character_id": None})

    # One face per character: a second face can no longer be swallowed by the
    # character the first face already claimed.
    for face_i, assigned in enumerate(_assign_one_to_one(face_hits)):
        if assigned is None:
            continue
        character_id, confidence = assigned
        face_log[face_i]["character_id"] = character_id
        if eval_faces[face_indices[face_i]]["candidates"] and eval_faces[face_indices[face_i]]["candidates"][0]["character_id"] == character_id:
            eval_faces[face_indices[face_i]]["calibrated_confidence"] = face_log[face_i]["p_correct"]
        eval_faces[face_indices[face_i]]["assigned_character_id"] = character_id
        char = db.get_character(character_id)
        if char is None:
            continue

        arc, as_of = _pick_arc(db, character_id, req.season, req.episode, None)
        visibility = _visibility(char, req.season, req.episode, arc)
        if character_id in timed['introduced']:
            visibility = 'full'
        also_in = actor_credits.cached_also_in(db, char, show_tmdb_id)     # cache only, never the network
        if visibility == "hidden":
            hidden_by_shield += 1
            continue
        eval_faces[face_indices[face_i]]["displayed_character_id"] = character_id
        if visibility == "limited":
            limited = _limited_result(char, confidence)
            limited["also_in"] = also_in
            characters.append(limited)
            continue

        with config_store.locked_config():
            cfg = config_store.read_config(_CONFIG_PATH)
            if (req.playback is not None and cfg.get('subtitle_epoch') == req.playback.context_epoch
                    and subtitle_context.enabled_for(cfg,req.show_id,req.season,req.episode)):
                timeline.remember_visual(char,req.season,req.episode,req.playback)
        timed = timeline.context(db,req.show_id,req.season,req.episode,req.playback)

        result = _build_character_result(char, confidence, arc)
        if face_log[face_i]["p_correct"] is not None and abs(face_log[face_i]["score"] - confidence) < 1e-3:     # only when this IS the face's top-1
            result["calibrated_confidence"] = face_log[face_i]["p_correct"]
        result["as_of"] = as_of
        result["also_in"] = also_in
        result['recall'] = recall.for_character(db, char, req.season, req.episode)
        result['saved_notes'] = recall.saved_notes_for_character(db, char, req.season, req.episode)
        result['story_role'] = story_roles.for_character(db, char, req.season, req.episode)
        result['relationship_summary'] = None
        result['current_arc'] = (result['saved_notes'] or {}).get('current_arc')
        result['last_seen_description'] = (result['saved_notes'] or {}).get('last_seen_description')
        # A verified introduction unlocks only dated facts, not legacy metadata.
        if not spoiler.is_met(char, req.season, req.episode, arc, None):
            for field in ('status', 'arc_type', 'last_seen_season', 'last_seen_episode'):
                result[field] = None
        _attach_timed_story(result, char, req.season, req.episode, req.playback, timed)
        characters.append(result)

    # Hedged tier: faces that missed the cut-off narrowly. Same spoiler shield; name and actor only.
    if 0 < _POSSIBLE_MIN < _SIMILARITY_THRESHOLD:
        claimed = {a[0] for a in _assign_one_to_one(face_hits) if a}
        for face_i, top in enumerate(face_top):
            if face_hits[face_i] or top is None or face_log[face_i]["margin"] < _MIN_MARGIN:
                continue
            cid, score = top
            if cid in claimed or not (_POSSIBLE_MIN <= score < _SIMILARITY_THRESHOLD):
                continue
            char = db.get_character(cid)
            if char is None:
                continue
            arc, _ = _pick_arc(db, cid, req.season, req.episode, None)
            if _visibility(char, req.season, req.episode, arc) == "hidden" and cid not in timed['introduced']:
                continue
            claimed.add(cid)
            row = _limited_result(char, score)
            row["possible"] = True
            row["also_in"] = actor_credits.cached_also_in(db, char, show_tmdb_id)
            characters.append(row)
            face_log[face_i]["possible_character_id"] = cid
            eval_faces[face_indices[face_i]]["possible_character_id"] = cid

    characters = _dedupe_and_rank(characters)

    not_sure = any_face_attempted and not characters and not hidden_by_shield
    for row in face_log:
        row["not_sure"] = not_sure and row["character_id"] is None
    accuracy.log_faces(_DATA_DIR, face_log, show_id=req.show_id,
                       season=req.season, episode=req.episode)

    response = {"characters": characters, "total_faces_detected": total_faces, "show_id": req.show_id}
    if not characters and hidden_by_shield:
        response["hidden_by_spoiler_shield"] = hidden_by_shield
    elif any_face_attempted and not characters:
        response["low_confidence"] = True

    # This is a separate local corpus, never a source for feedback or outgoing image requests.
    # Failures here must not change an already-built recognition response.
    try:
        if config_store.read_config(_CONFIG_PATH).get("eval_mode") is True:
            eval_store.save_capture(_DATA_DIR, _CONFIG_PATH, base64.b64decode(req.image),
                image.shape[1], image.shape[0], {
                    "show_id": req.show_id, "season": req.season, "episode": req.episode, "progress": req.progress,
                    "capture_scope": "whole_display", "faces": eval_faces, "response": response,
                    "visible_character_ids": [c["character_id"] for c in db.get_show_characters(req.show_id)
                        if _visibility(c, req.season, req.episode, _pick_arc(db, c["character_id"], req.season, req.episode, None)[0]) != "hidden"],
                    "thresholds": {"similarity": _SIMILARITY_THRESHOLD, "margin": _MIN_MARGIN, "possible_min": _POSSIBLE_MIN,
                                   "detector": _MIN_DET_SCORE},
                    "model": {"name": _MODEL_NAME, "det_size": [640, 640]},
                    "gallery": eval_store.gallery_version(_DATA_DIR, req.show_id, index),
                    "calibration_version": eval_store.digest(Path(calibration.__file__).read_bytes()),
                    "app": eval_store.app_version()})
    except Exception:
        eval_store.note_failure(_DATA_DIR)
    return response


@app.post("/load-show")
def load_show(req: LoadShowRequest):
    show_id = req.show_id

    if not db.show_exists(show_id):
        raise HTTPException(status_code=404, detail=f"Show '{show_id}' not in database")

    index_path = _DATA_DIR / "shows" / show_id / "embeddings.faiss"
    if not index_path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"No FAISS index found for '{show_id}' at {index_path}",
        )

    idx = FaceIndex()
    idx.load(index_path)
    indexes[show_id] = idx

    character_count = len(db.get_show_characters(show_id))
    return {"status": "loaded", "character_count": character_count}


# ------------------------------------------------------------------
# Entry point
# ------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000)
