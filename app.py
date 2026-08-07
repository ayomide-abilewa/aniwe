import hashlib
import json

import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv

from aniwe import backends, lines, sfx, stt, tts, vision
from aniwe.personas import ROSTER
from aniwe.secrets import load_local_secrets
from aniwe.session import new_session

load_dotenv()
load_local_secrets()
st.set_page_config(page_title="Aniwe", page_icon="🌸", layout="wide")

VISITOR_NAME = "Cosplayer"
# How many rounds of free chat happen after the rating before the host wraps up.
MAX_EXCHANGES = 4


def reset_session() -> None:
    for key in list(st.session_state):
        del st.session_state[key]
    _init_session()


def _init_session() -> None:
    st.session_state.cast = new_session()
    st.session_state.stage = "welcome"
    st.session_state.messages = []
    st.session_state.exchanges = 0


def say(text: str) -> None:
    cast = st.session_state.cast
    # Audio tags are directions for the voice engine, not dialogue. Keep them off screen.
    st.session_state.messages.append((cast.persona.name, tts.strip_tags(text)))
    audio, provider, warning = tts.speak(text, cast.persona, cast.rng)
    if audio is not None:
        st.session_state.audio = audio
        # Piper renders WAV; ElevenLabs returns MP3.
        st.session_state.audio_format = "audio/wav" if provider == "piper" else "audio/mp3"
    else:
        st.session_state.browser_speech = tts.strip_tags(text)
    if warning:
        st.session_state.voice_error = warning


def overall_score(ratings: dict[str, int]) -> int:
    # Lives in aniwe.lines so it can be unit-tested without importing this page.
    return lines.overall_score(ratings)


def play_browser_speech(text: str, persona) -> None:
    """Last-resort voice, used when wifi dies. Still varies per host: ten characters
    sharing one flat browser voice is what makes a booth feel like filling in a form."""
    encoded = json.dumps(text)
    components.html(
        f"""
        <script>
        const text = {encoded};
        function speak() {{
          window.speechSynthesis.cancel();
          const utterance = new SpeechSynthesisUtterance(text);
          const voices = window.speechSynthesis.getVoices();
          utterance.voice = voices.find(v => /female|zira|aria|jenny|nanami/i.test(v.name))
                         || voices.find(v => /^en/i.test(v.lang))
                         || voices[0];
          utterance.rate = {persona.speech_rate};
          utterance.pitch = {persona.speech_pitch};
          utterance.volume = 1.0;
          window.speechSynthesis.speak(utterance);
        }}
        if (window.speechSynthesis.getVoices().length) speak();
        else window.speechSynthesis.onvoiceschanged = speak;
        </script>
        """,
        height=0,
    )


def listen(key: str) -> str:
    """Push-to-talk widget. Returns the transcript for this recorder.

    The transcript lives in session state because Streamlit reruns on every
    interaction and `st.audio_input` hands back the same take each time. Transcribing
    inline would either lose the text on the next rerun or run Whisper again over
    audio we already did.
    """
    store, fingerprint_key = f"transcript_{key}", f"audio_fp_{key}"

    if not stt.is_available():
        st.caption("Voice input needs faster-whisper — `pip install -r requirements.txt`.")
        return ""

    recording = st.audio_input("🎤 Tap to talk", key=key)
    if recording is None:
        return st.session_state.get(store, "")

    audio_bytes = recording.getvalue()
    # Hash, not length. Two takes of the same byte count are common with a fixed-rate
    # recorder, and a length-keyed cache silently replays the previous transcript —
    # the visitor's second answer disappears and the host replies to their first.
    fingerprint = hashlib.sha1(audio_bytes).hexdigest()
    if st.session_state.get(fingerprint_key) != fingerprint:
        with st.spinner(f"Listening… (Whisper {stt.model_size()})"):
            try:
                text = stt.transcribe(audio_bytes)
            except Exception as exc:
                st.error(f"Could not transcribe that: {exc}")
                return st.session_state.get(store, "")
        st.session_state[fingerprint_key] = fingerprint
        st.session_state[store] = text
        if not text:
            st.warning("I didn't catch that — try again, a little closer to the mic.")

    return st.session_state.get(store, "")


if "stage" not in st.session_state:
    _init_session()

cast = st.session_state.cast

st.title("🌸 Aniwe — Adaptive Cosplay Host")
st.caption("Aniwe Project Nigeria · convention booth prototype")

with st.sidebar:
    st.subheader("Session")
    st.write(f"Host: **{cast.persona.name}**")
    st.caption(cast.persona.archetype.title())
    st.write(f"Stage: **{st.session_state.stage.title()}**")
    if st.button("Next cosplayer", use_container_width=True):
        reset_session()
        st.rerun()
    st.divider()
    st.caption("Backends")
    st.write(f"Vision: {backends.status_line()}")
    if st.session_state.get("result", {}).get("_model"):
        # Which model actually answered. The chain falls through when one refuses, and
        # a weaker model still scores costumes fine while missing the character name.
        # That's the one failure that looks like a broken app instead of a swapped model.
        st.caption(f"Model: {st.session_state.result['_model']}")
    st.write(f"Voice out: {tts.status_line()}")
    st.write(f"Voice in: {'Whisper ' + stt.model_size() if stt.is_available() else 'unavailable'}")
    if st.session_state.get("result", {}).get("_latency_seconds"):
        st.metric("Last vision response", f"{st.session_state.result['_latency_seconds']} sec")
    repaired = st.session_state.get("result", {}).get("_repaired")
    if repaired:
        # A substituted score is a guess, not a judgement. Tell the operator.
        st.warning(f"{len(repaired)} field(s) missing from the model; defaults filled in.")
        with st.expander("Which fields"):
            for field in repaired:
                st.caption(field)
    st.divider()
    with st.expander(f"Cast ({len(ROSTER)})"):
        for persona in ROSTER:
            marker = "▶ " if persona.id == cast.persona.id else ""
            st.write(f"{marker}**{persona.name}** — {persona.archetype}")
    st.caption(f"Seed: {cast.seed}")

avatar, interaction = st.columns([1, 1.45])

with avatar:
    st.markdown(f"## ✨ {cast.persona.name}")
    st.markdown(f"# {cast.kaomoji}")
    st.caption(cast.persona.archetype.title())
    if st.session_state.get("audio"):
        st.audio(
            st.session_state.audio,
            format=st.session_state.get("audio_format", "audio/mp3"),
            autoplay=True,
        )
        st.session_state.audio = None
    if st.session_state.get("browser_speech"):
        play_browser_speech(st.session_state.browser_speech, cast.persona)
        st.session_state.browser_speech = None
    if st.session_state.get("voice_error"):
        st.warning(st.session_state.pop("voice_error"))

with interaction:
    stage = st.session_state.stage

    st.subheader("Conversation")
    conversation = st.container(height=430, border=True)
    with conversation:
        if not st.session_state.messages:
            st.caption(f"Tap below to meet {cast.persona.name}.")
        for speaker, text in st.session_state.messages:
            is_host = speaker == cast.persona.name
            with st.chat_message(
                "assistant" if is_host else "user", avatar="🌸" if is_host else "🧑"
            ):
                st.markdown(f"**{speaker}**")
                st.write(text)

    if stage == "welcome":
        if st.button(
            f"🌸 Meet {cast.persona.name}", type="primary", use_container_width=True
        ):
            say(cast.greeting)
            st.session_state.stage = "permission"
            st.rerun()

    elif stage == "permission":
        yes, no = st.columns(2)
        if yes.button("⚡ Rate my cosplay", type="primary", use_container_width=True):
            st.session_state.messages.append((VISITOR_NAME, "Rate my cosplay!"))
            say(lines.camera_ready(cast))
            st.session_state.stage = "photo"
            st.rerun()
        if no.button("Just looking", use_container_width=True):
            st.session_state.messages.append((VISITOR_NAME, "Just looking for now."))
            say(lines.declined(cast))
            st.session_state.stage = "closing"
            st.rerun()

    elif stage == "photo":
        source = st.radio("Photo source", ["Camera", "Upload"], horizontal=True)
        image = (
            st.camera_input("Strike a pose!")
            if source == "Camera"
            else st.file_uploader("Choose a photo", type=["jpg", "jpeg", "png", "webp"])
        )

        spoken = listen("photo_voice")
        typed = st.text_input(
            f"Or type anything you want {cast.persona.name} to know (optional)"
        )
        message = spoken or typed
        if spoken:
            st.info(f"Heard: “{spoken}”")

        if st.button("⚡ Analyze my cosplay", type="primary", use_container_width=True):
            if image is None:
                st.error("Take or upload a photo first.")
            else:
                try:
                    sfx.play_shutter()
                    with st.spinner(lines.thinking(cast, "studying the photo")):
                        image_bytes = image.getvalue()
                        result = vision.analyze_cosplay(
                            image_bytes,
                            image.type,
                            message,
                            cast.persona,
                            cast.mood,
                            cast.quirk,
                        )
                    st.session_state.cosplay_image = image_bytes
                    st.session_state.cosplay_mime = image.type
                    if message.strip():
                        st.session_state.messages.append((VISITOR_NAME, message.strip()))
                    st.session_state.result = result
                    say(
                        lines.reveal(
                            cast,
                            result["character_guess"],
                            overall_score(result["ratings"]),
                            result.get("spoken_response", ""),
                        )
                    )
                    st.session_state.stage = "confirmation"
                    st.rerun()
                except Exception as exc:
                    st.error(f"Analysis failed: {exc}")

    elif stage == "confirmation":
        result = st.session_state.result
        guess = result["character_guess"]
        st.markdown(f"**Current guess:** {guess}")
        # A guess with no name in it is a miss, not a guess. Default the radio to
        # "correct it" so nobody gets asked to confirm a non-answer.
        vague = "character_guess" in result.get("_repaired", []) or vision.is_vague_guess(guess)
        if vague:
            st.info(f"{cast.persona.name} couldn't place this one - tell them who it is.")
        correct = st.radio(
            f"Is {cast.persona.name}'s guess correct?",
            ["Yes, correct!", "No, let me correct it"],
            index=1 if vague else 0,
        )
        actual = st.text_input(
            "Who is the character?", disabled=correct.startswith("Yes")
        )
        if st.button("Continue to my rating", type="primary", use_container_width=True):
            if correct.startswith("No") and not actual.strip():
                st.error(f"Tell {cast.persona.name} the correct character first.")
            else:
                is_right = correct.startswith("Yes")
                character = result["character_guess"] if is_right else actual.strip()
                st.session_state.messages.append(
                    (
                        VISITOR_NAME,
                        "Yes, correct!" if is_right else f"No — I'm cosplaying {character}.",
                    )
                )
                st.session_state.confirmed_character = character
                if not is_right:
                    try:
                        with st.spinner(lines.thinking(cast, f"re-checking against {character}")):
                            st.session_state.result = vision.analyze_cosplay(
                                st.session_state.cosplay_image,
                                st.session_state.cosplay_mime,
                                f"The visitor confirms the character is {character}. "
                                "Re-rate specifically against that character.",
                                cast.persona,
                                cast.mood,
                                cast.quirk,
                            )
                    except Exception as exc:
                        # Keep the first analysis rather than dropping the visitor.
                        st.warning(f"Couldn't re-check against {character} ({exc}) - showing the original read.")
                st.session_state.stage = "rating"
                say(lines.confirmation(cast, character, is_right))
                st.rerun()

    elif stage == "rating":
        result = st.session_state.result
        ratings = result["ratings"]
        reasons = result["rating_reasons"]
        overall = overall_score(ratings)

        letter, tag = lines.rank(overall)
        best = max(ratings, key=lambda key: ratings[key])
        worst = min(ratings, key=lambda key: ratings[key])

        headline, badge = st.columns([2, 1])
        headline.subheader(f"Final cosplay score: {overall}/100")
        badge.metric("Rank", letter, tag)

        # Dict-of-lists, not dict-of-scalars. Scalars won't convert to a DataFrame and
        # would blow up on the single most important screen of the session.
        st.bar_chart(
            {
                "category": [key.replace("_", " ").title() for key in ratings],
                "score": list(ratings.values()),
            },
            x="category",
            y="score",
            horizontal=True,
        )
        st.write(f"⭐ **What stood out:** {result['compliment']}")
        st.write(f"⚡ **How to power up:** {result['suggestion']}")

        # One tight line per category. The old version gave every score its own
        # paragraph, which shoved the conversation box off screen and read like a
        # school report. Not what someone waiting in a queue wants.
        with st.expander("Score breakdown", expanded=True):
            for category, score in ratings.items():
                mark = "🔥" if category == best else ("🎯" if category == worst else "・")
                st.markdown(
                    f"{mark} **{category.replace('_', ' ').title()}** `{score}/10` "
                    f"- {reasons[category]}"
                )

        if not st.session_state.get("rating_spoken"):
            st.session_state.rating_spoken = True
            say(
                lines.rating_speech(
                    cast,
                    overall,
                    ratings,
                    reasons,
                    result["compliment"],
                    result["suggestion"],
                    result["follow_up_question"],
                )
            )
            st.rerun()

        # Runs on the next rerun so the drum roll and sting land with the spoken
        # verdict, instead of playing into silence a beat before it.
        if not st.session_state.get("rating_sfx"):
            st.session_state.rating_sfx = True
            sfx.play_rank(letter, roll_seconds=0.7)

        st.divider()
        st.caption(
            f"Talk to {cast.persona.name} — "
            f"{MAX_EXCHANGES - st.session_state.exchanges} exchanges left"
        )
        spoken = listen(f"chat_voice_{st.session_state.exchanges}")
        typed = st.chat_input("…or type your answer")
        reply = spoken or typed

        if reply:
            st.session_state.messages.append((VISITOR_NAME, reply.strip()))
            st.session_state.exchanges += 1
            try:
                with st.spinner(lines.thinking(cast)):
                    response = vision.converse(
                        st.session_state.messages,
                        cast.persona,
                        cast.mood,
                        cast.quirk,
                        st.session_state.get("confirmed_character", "your character"),
                        overall,
                    )
                say(response)
            except Exception as exc:
                st.error(f"Could not reply: {exc}")

            if st.session_state.exchanges >= MAX_EXCHANGES:
                say(lines.closing(cast))
                st.session_state.stage = "closing"
            st.rerun()

        if st.button("Wrap it up", use_container_width=True):
            say(lines.closing(cast))
            st.session_state.stage = "closing"
            st.rerun()

    elif stage == "closing":
        st.success(lines.sign_off(cast))
        if st.button(
            "Welcome the next cosplayer", type="primary", use_container_width=True
        ):
            reset_session()
            st.rerun()
