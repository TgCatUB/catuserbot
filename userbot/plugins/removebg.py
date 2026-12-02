# Special credits: @spechide (ported from uniborg)

import asyncio
import os
from io import BytesIO

import aiofiles
import httpx
from PIL import Image

from userbot import Convert, catub

from ..Config import Config
from ..core.managers import edit_delete, edit_or_reply
from ..helpers.utils import reply_id
from ..sql_helper.globals import addgvar, gvarstatus

plugin_category = "utils"

DEFAULT_MODEL = "u2netp"
MODEL_ALIASES = {
    "u2netp": "u2netp",
    "fast": "u2netp",
    "5mb": "u2netp",
    "default": "u2netp",
    "u2net_human_seg": "u2net_human_seg",
    "human": "u2net_human_seg",
    "hd": "u2net_human_seg",
    "176mb": "u2net_human_seg",
}

try:
    from rembg import new_session, remove

    HAS_REMBG = True
except Exception:
    HAS_REMBG = False
    new_session = None
    remove = None

# Cache only the active model session to keep RAM usage low
_SESSION_CACHE = {"name": None, "session": None}


def _get_active_model() -> str:
    db_model = gvarstatus("REMBG_MODEL")
    if db_model and db_model in ("u2netp", "u2net_human_seg"):
        return db_model
    cfg_model = getattr(Config, "REMBG_MODEL", None)
    if cfg_model and cfg_model in ("u2netp", "u2net_human_seg"):
        return cfg_model
    return DEFAULT_MODEL


def _remove_bg_local(input_bytes: bytes, model_name: str) -> bytes:
    if _SESSION_CACHE["name"] != model_name or _SESSION_CACHE["session"] is None:
        _SESSION_CACHE["session"] = None
        _SESSION_CACHE["name"] = model_name
        _SESSION_CACHE["session"] = new_session(model_name)
    img = Image.open(BytesIO(input_bytes))
    out = remove(img, session=_SESSION_CACHE["session"])
    buf = BytesIO()
    out.save(buf, format="PNG")
    return buf.getvalue()


async def ReTrieveFile(input_file_name):
    model_name = _get_active_model()
    async with aiofiles.open(input_file_name, "rb") as f:
        content = await f.read()
    return await asyncio.to_thread(_remove_bg_local, content, model_name)


async def ReTrieveURL(input_url):
    model_name = _get_active_model()
    async with httpx.AsyncClient(follow_redirects=True, timeout=30) as client:
        img_res = await client.get(input_url)
        if img_res.status_code != 200:
            raise RuntimeError(f"Failed to fetch image from URL (HTTP {img_res.status_code})")
        content = img_res.content
    return await asyncio.to_thread(_remove_bg_local, content, model_name)


@catub.cat_cmd(
    pattern=r"setrmbg(?:\s|$)([\s\S]*)",
    command=("setrmbg", plugin_category),
    info={
        "header": "Select the local AI model used for background removal.",
        "description": (
            "By default, the lightweight 5 MB base model (u2netp) is used to conserve "
            "RAM and storage. For significantly sharper edges and better results on "
            "portraits and human subjects, switch to the 176 MB model (u2net_human_seg)."
        ),
        "options": {
            "u2netp (5mb / fast)": "Default lightweight 5 MB base model (low RAM, fast).",
            "u2net_human_seg (176mb / hd / human)": "High-accuracy 176 MB model for better results.",
        },
        "usage": [
            "{tr}setrmbg",
            "{tr}setrmbg 5mb",
            "{tr}setrmbg 176mb",
        ],
    },
)
async def set_rembg_model(event):
    "Configure the local rembg model."
    arg = (event.pattern_match.group(1) or "").strip().lower()
    if not arg:
        current = _get_active_model()
        desc = "5 MB base model" if current == "u2netp" else "176 MB high-accuracy model"
        return await edit_or_reply(
            event,
            f"**Current `.rmbg` model:** `{current}` ({desc})\n"
            "_Note: The 5 MB base model is enabled by default to save system resources. "
            "For higher-precision cutouts, switch to the 176 MB model._\n\n"
            "**Switch with:**\n"
            "• `.setrmbg 5mb` (`u2netp`) — Lightweight 5 MB base model (default)\n"
            "• `.setrmbg 176mb` (`u2net_human_seg`) — High-accuracy 176 MB model",
        )

    chosen = MODEL_ALIASES.get(arg)
    if not chosen:
        return await edit_delete(
            event,
            "**Invalid model.** Use `5mb` (`u2netp`) or `176mb` (`u2net_human_seg`).",
            8,
        )

    addgvar("REMBG_MODEL", chosen)
    if _SESSION_CACHE["name"] != chosen:
        _SESSION_CACHE["name"] = None
        _SESSION_CACHE["session"] = None

    note = (
        "5 MB base model (resource-saving default)"
        if chosen == "u2netp"
        else "176 MB high-accuracy model (downloads on first use if not cached)"
    )
    await edit_delete(event, f"**`.rmbg` model set to:** `{chosen}` ({note})", 8)


@catub.cat_cmd(
    pattern=r"(rmbg|srmbg)(?:\s|$)([\s\S]*)",
    command=("rmbg", plugin_category),
    info={
        "header": "To remove background of an image/sticker/image link.",
        "description": (
            "By default, this plugin uses the lightweight 5 MB base model (u2netp) "
            "to conserve RAM and disk resources. For significantly sharper edges and "
            "better results—especially on portraits and human subjects—you can switch "
            "to the 176 MB high-accuracy model (u2net_human_seg) anytime with .setrmbg 176mb."
        ),
        "options": {
            "rmbg": "to get output as png format",
            "srmbg": "To get output as webp format (sticker).",
        },
        "usage": [
            "{tr}rmbg",
            "{tr}srmbg",
            "{tr}rmbg image link",
            "{tr}srmbg image link",
        ],
    },
)
async def remove_background(event):
    "To remove background of an image."
    if not HAS_REMBG:
        return await edit_delete(
            event,
            "`rembg is not installed. Run: pip install 'rembg[cpu]'`",
            10,
        )

    cmd = event.pattern_match.group(1)
    input_str = event.pattern_match.group(2)
    message_id = await reply_id(event)
    active_model = _get_active_model()
    status_hint = (
        "`Removing background (5 MB base model)... Tip: use .setrmbg 176mb for higher quality.`"
        if active_model == "u2netp"
        else "`Removing background (176 MB HD model)...`"
    )

    try:
        if event.reply_to_msg_id and not input_str:
            reply_message = await event.get_reply_message()
            catevent = await edit_or_reply(event, status_hint)
            file_name = await Convert.to_image(
                event, reply_message, dirct="./temp", file="rmbgimage.png", noedits=True
            )
            if not file_name[1]:
                return await edit_delete(event, "**Error:** __Unable to extract image from this media__")
            output_bytes = await ReTrieveFile(file_name[1])
            if os.path.exists(file_name[1]):
                os.remove(file_name[1])
        elif input_str:
            catevent = await edit_or_reply(event, status_hint)
            output_bytes = await ReTrieveURL(input_str.strip())
        else:
            return await edit_delete(
                event,
                "__Reply to any media file with .rmbg/.srmbg or provide an image link along with the command__",
            )
    except Exception as e:
        return await edit_delete(catevent if "catevent" in locals() else event, f"**Error:** `{e}`", 10)

    if not output_bytes:
        return await edit_delete(catevent, "**Error:** `Failed to process image background.`", 10)

    remove_bg_image = "./temp/backgroundless.png"
    async with aiofiles.open(remove_bg_image, "wb") as file:
        await file.write(output_bytes)

    await catevent.delete()
    if cmd == "srmbg":
        file = (await Convert.to_sticker(catevent, remove_bg_image, file="rmbgsticker.webp", noedits=True))[1]
        await event.client.send_file(
            event.chat_id,
            file,
            reply_to=message_id,
        )
    else:
        file = remove_bg_image
        await event.client.send_file(
            event.chat_id,
            file,
            force_document=True,
            reply_to=message_id,
        )
    if os.path.exists(file):
        os.remove(file)
