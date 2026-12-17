import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

TOKEN = os.environ["BOT_TOKEN"]
DATA = Path(os.environ.get("TAPLINK_DATA", "/var/www/dzb/data/taplink.js"))
ADMIN_PATH = Path(os.environ.get("ADMIN_FILE", "/opt/dzb-bot/admin_id"))
BACKUP = Path(os.environ.get("TAPLINK_BACKUP", "/opt/dzb-bot/taplink.js.bak"))
SITE = os.environ.get("SITE_URL", "http://194.32.98.62/")
API = "https://api.telegram.org/bot" + TOKEN + "/"

MENU = {
    "keyboard": [[{"text": "Отобразить ссылки"}], [{"text": "Добавить ссылку"}]],
    "resize_keyboard": True,
    "is_persistent": True,
}

SESS = {}


def api(method, **payload):
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        API + method,
        data=raw,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(detail)
    if not body.get("ok"):
        raise RuntimeError(str(body))
    return body.get("result")


def send(chat, text, markup=None):
    payload = {"chat_id": chat, "text": text}
    if markup:
        payload["reply_markup"] = markup
    return api("sendMessage", **payload)


def edit_or_send(chat, mid, text, markup):
    keyboard = markup if markup is not None else {"inline_keyboard": []}
    try:
        api(
            "editMessageText",
            chat_id=chat,
            message_id=mid,
            text=text,
            reply_markup=keyboard,
        )
    except Exception:
        send(chat, text, markup)


def load():
    text = DATA.read_text(encoding="utf-8")
    raw = text.split("=", 1)[1].strip()
    if raw.endswith(";"):
        raw = raw[:-1].strip()
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise RuntimeError("bad taplink")
    if not isinstance(data.get("links"), list):
        data["links"] = []
    return data


def save(data):
    payload = "window.TAPLINK = " + json.dumps(data, ensure_ascii=False, indent=2) + ";\n"
    BACKUP.parent.mkdir(parents=True, exist_ok=True)
    if DATA.exists():
        BACKUP.write_text(DATA.read_text(encoding="utf-8"), encoding="utf-8")
    tmp = DATA.with_name("taplink.js.tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(DATA)


def bundle():
    data = load()
    links = sorted(
        data["links"],
        key=lambda item: (
            item.get("order") if isinstance(item.get("order"), int) else 0,
            str(item.get("id") or ""),
        ),
    )
    return data, links


def persist(data, links):
    data["links"] = links
    save(data)


def find(links, link_id):
    for index, item in enumerate(links, 1):
        if item.get("id") == link_id:
            return index, item
    return None, None


def read_admin():
    if not ADMIN_PATH.exists():
        return None
    raw = ADMIN_PATH.read_text(encoding="utf-8").strip()
    if not raw.isdigit():
        return None
    return int(raw)


def claim(user):
    ADMIN_PATH.parent.mkdir(parents=True, exist_ok=True)
    ADMIN_PATH.write_text(str(user), encoding="utf-8")


def card_text(index, item):
    state = "на сайте" if item.get("enabled", True) else "скрыта"
    meta = item.get("meta") or "—"
    description = item.get("description") or "—"
    href = item.get("href") or "—"
    order = item.get("order") if isinstance(item.get("order"), int) else 0
    return (
        f"{index:02d}  {item.get('label') or '—'}\n"
        f"метка: {meta}\n"
        f"порядок: {order} · {state}\n"
        f"текст: {description}\n"
        f"адрес: {href}"
    )


def editor_kb(item):
    link_id = item["id"]
    flag = "Скрыть с сайта" if item.get("enabled", True) else "Показать на сайте"
    return {
        "inline_keyboard": [
            [
                {"text": "Название", "callback_data": f"e:{link_id}:l"},
                {"text": "Метка", "callback_data": f"e:{link_id}:m"},
            ],
            [
                {"text": "Описание", "callback_data": f"e:{link_id}:d"},
                {"text": "Адрес", "callback_data": f"e:{link_id}:h"},
            ],
            [
                {"text": "Порядок", "callback_data": f"e:{link_id}:o"},
                {"text": flag, "callback_data": f"t:{link_id}"},
            ],
            [{"text": "Удалить", "callback_data": f"d:{link_id}"}],
            [{"text": "К списку", "callback_data": "list"}],
        ]
    }


def check_href(text):
    if not (text.startswith("https://") or text.startswith("http://")):
        return "Адрес должен начинаться с https://"
    if " " in text or len(text) > 500:
        return "Адрес без пробелов, до 500 знаков."
    return None


def apply_field(item, key, text):
    if key == "l":
        if not text or len(text) > 80:
            return "Название нужно, до 80 знаков."
        item["label"] = text
    elif key == "m":
        if text != "-" and len(text) > 40:
            return "Метка до 40 знаков."
        item["meta"] = "" if text == "-" else text
    elif key == "d":
        if text != "-" and len(text) > 500:
            return "Описание до 500 знаков."
        item["description"] = "" if text == "-" else text
    elif key == "h":
        err = check_href(text)
        if err:
            return err
        item["href"] = text
    elif key == "o":
        try:
            num = int(text)
        except ValueError:
            return "Нужно целое число."
        if abs(num) > 100000:
            return "Слишком большое число."
        item["order"] = num
    else:
        return "Неизвестное поле."
    return None


def new_id(links):
    taken = {item.get("id") for item in links}
    base = "l" + str(int(time.time()))
    candidate = base
    extra = 0
    while candidate in taken:
        extra += 1
        candidate = base + str(extra)
    return candidate


def show_all(chat):
    try:
        _, links = bundle()
    except Exception as exc:
        send(chat, "Не смог прочитать файл ссылок.")
        print("load", exc, flush=True)
        return
    if not links:
        send(
            chat,
            "Ссылок пока нет.",
            {"inline_keyboard": [[{"text": "Добавить ссылку", "callback_data": "add"}]]},
        )
        return
    blocks = [card_text(index, item) for index, item in enumerate(links, 1)]
    text = "\n\n".join(blocks)
    if len(text) > 3900:
        for index, item in enumerate(links, 1):
            send(
                chat,
                card_text(index, item),
                {
                    "inline_keyboard": [
                        [{"text": "Изменить", "callback_data": f"o:{item['id']}"}]
                    ]
                },
            )
        return
    rows = []
    for index, item in enumerate(links, 1):
        title = f"{index:02d}  {item.get('label') or '—'}"
        rows.append([{"text": title[:60], "callback_data": f"o:{item['id']}"}])
    rows.append([{"text": "Добавить ссылку", "callback_data": "add"}])
    send(chat, text, {"inline_keyboard": rows})


def open_editor(chat, mid, link_id):
    try:
        _, links = bundle()
    except Exception:
        send(chat, "Не смог прочитать файл ссылок.")
        return
    index, item = find(links, link_id)
    if not item:
        edit_or_send(chat, mid, "Этой ссылки уже нет.", None)
        return
    edit_or_send(chat, mid, card_text(index, item), editor_kb(item))


def start_add(chat):
    SESS[chat] = {"mode": "add", "step": "label", "draft": {}}
    send(chat, "Название новой ссылки.")


FIELD_PROMPTS = {
    "l": "Новое название.",
    "m": "Новая метка. Короткое слово, например «афиша». «-» уберёт метку.",
    "d": "Новый текст под ссылкой. «-» очистит текст.",
    "h": "Новый адрес. Полный, с https://",
    "o": "Новый порядок. Меньше число — выше в списке.",
}


def on_start(chat, user):
    admin = read_admin()
    if admin is None:
        claim(user)
        send(
            chat,
            "Меню ссылок.\n\n"
            "Отобразить ссылки — все поля по каждой. Нажатие на строку открывает правку: название, метка, текст, адрес, порядок, скрыть или удалить.\n"
            "Добавить ссылку — новая строка на сайте.\n\n"
            f"Сайт: {SITE}\n"
            "Редактор — тот, кто первым нажал старт. Это ты.",
            MENU,
        )
        return
    if admin == user:
        send(chat, f"Меню на месте.\nСайт: {SITE}", MENU)
        return
    send(chat, "Правки закрыты.")


def take_add(chat, text, sess):
    step = sess["step"]
    draft = sess["draft"]
    if step == "label":
        if not text or len(text) > 80:
            send(chat, "Название нужно, до 80 знаков.")
            return
        draft["label"] = text
        sess["step"] = "meta"
        send(chat, "Метка, коротко: афиша, канал, видео. «-» если без метки.")
        return
    if step == "meta":
        if text != "-" and len(text) > 40:
            send(chat, "Метка до 40 знаков.")
            return
        draft["meta"] = "" if text == "-" else text
        sess["step"] = "description"
        send(chat, "Текст под ссылкой. «-» если без текста.")
        return
    if step == "description":
        if text != "-" and len(text) > 500:
            send(chat, "Описание до 500 знаков.")
            return
        draft["description"] = "" if text == "-" else text
        sess["step"] = "href"
        send(chat, "Адрес. Полный, с https://")
        return
    err = check_href(text)
    if err:
        send(chat, err)
        return
    try:
        data, links = bundle()
    except Exception:
        send(chat, "Не смог прочитать файл ссылок.")
        return
    order = 10
    numbers = [item.get("order") for item in links if isinstance(item.get("order"), int)]
    if numbers:
        order = max(numbers) + 10
    item = {
        "id": new_id(links),
        "order": order,
        "enabled": True,
        "label": draft["label"],
        "meta": draft.get("meta") or "",
        "description": draft.get("description") or "",
        "href": text,
    }
    links.append(item)
    persist(data, links)
    SESS.pop(chat, None)
    index, _ = find(links, item["id"])
    send(chat, "Добавил. На сайте она уже есть.")
    send(chat, card_text(index or len(links), item), editor_kb(item))


def take_edit(chat, text, sess):
    try:
        data, links = bundle()
    except Exception:
        send(chat, "Не смог прочитать файл ссылок.")
        return
    index, item = find(links, sess["id"])
    if not item:
        SESS.pop(chat, None)
        send(chat, "Этой ссылки уже нет.")
        return
    err = apply_field(item, sess["key"], text)
    if err:
        send(chat, err)
        return
    persist(data, links)
    _, links = bundle()
    index, item = find(links, sess["id"])
    SESS.pop(chat, None)
    send(chat, "Записал. На сайте обновится при открытии.")
    if item:
        send(chat, card_text(index, item), editor_kb(item))


def on_message(msg):
    chat_obj = msg.get("chat") or {}
    if chat_obj.get("type") != "private":
        return
    user_obj = msg.get("from") or {}
    if "id" not in user_obj:
        return
    chat = chat_obj["id"]
    user = user_obj["id"]
    text = (msg.get("text") or "").strip()
    if text.startswith("/start"):
        on_start(chat, user)
        return
    admin = read_admin()
    if admin is None:
        send(chat, "Нажми /start.")
        return
    if admin != user:
        send(chat, "Правки закрыты.")
        return
    if text in ("/cancel", "Отмена"):
        SESS.pop(chat, None)
        send(chat, "Ок.", MENU)
        return
    if text == "Отобразить ссылки":
        SESS.pop(chat, None)
        show_all(chat)
        return
    if text == "Добавить ссылку":
        start_add(chat)
        return
    if text.startswith("/"):
        send(chat, "Кнопки снизу: отобразить ссылки или добавить.", MENU)
        return
    if not text:
        send(chat, "Нужен текст.")
        return
    sess = SESS.get(chat)
    if not sess:
        send(chat, "Кнопки снизу: отобразить ссылки или добавить.", MENU)
        return
    if sess["mode"] == "add":
        take_add(chat, text, sess)
        return
    if sess["mode"] == "edit":
        take_edit(chat, text, sess)


def on_callback(cq):
    msg = cq.get("message") or {}
    chat_obj = msg.get("chat") or {}
    if chat_obj.get("type") != "private":
        api("answerCallbackQuery", callback_query_id=cq["id"])
        return
    user = (cq.get("from") or {}).get("id")
    chat = chat_obj.get("id")
    mid = msg.get("message_id")
    data = cq.get("data") or ""
    api("answerCallbackQuery", callback_query_id=cq["id"])
    admin = read_admin()
    if admin is None or user != admin or chat is None:
        return
    if data == "list":
        SESS.pop(chat, None)
        show_all(chat)
        return
    if data == "add":
        start_add(chat)
        return
    parts = data.split(":")
    kind = parts[0]
    if len(parts) < 2:
        return
    link_id = parts[1]
    if kind == "o":
        SESS.pop(chat, None)
        open_editor(chat, mid, link_id)
        return
    if kind == "e" and len(parts) == 3 and parts[2] in FIELD_PROMPTS:
        SESS[chat] = {"mode": "edit", "id": link_id, "key": parts[2]}
        send(chat, FIELD_PROMPTS[parts[2]])
        return
    if kind == "t":
        try:
            stored, links = bundle()
        except Exception:
            send(chat, "Не смог прочитать файл ссылок.")
            return
        index, item = find(links, link_id)
        if not item:
            edit_or_send(chat, mid, "Этой ссылки уже нет.", None)
            return
        item["enabled"] = not item.get("enabled", True)
        persist(stored, links)
        edit_or_send(chat, mid, card_text(index, item), editor_kb(item))
        return
    if kind == "d":
        try:
            _, links = bundle()
        except Exception:
            send(chat, "Не смог прочитать файл ссылок.")
            return
        _, item = find(links, link_id)
        if not item:
            edit_or_send(chat, mid, "Этой ссылки уже нет.", None)
            return
        label = item.get("label") or "ссылку"
        edit_or_send(
            chat,
            mid,
            f"Удалить «{label}»?",
            {
                "inline_keyboard": [[
                    {"text": "Удалить", "callback_data": f"y:{link_id}"},
                    {"text": "Оставить", "callback_data": f"n:{link_id}"},
                ]]
            },
        )
        return
    if kind == "y":
        try:
            stored, links = bundle()
        except Exception:
            send(chat, "Не смог прочитать файл ссылок.")
            return
        _, item = find(links, link_id)
        if not item:
            edit_or_send(chat, mid, "Этой ссылки уже нет.", None)
            return
        label = item.get("label") or "ссылку"
        links = [row for row in links if row.get("id") != link_id]
        persist(stored, links)
        SESS.pop(chat, None)
        edit_or_send(chat, mid, f"Удалил «{label}».", None)
        return
    if kind == "n":
        open_editor(chat, mid, link_id)


def dispatch(update):
    if "message" in update:
        on_message(update["message"])
    elif "callback_query" in update:
        on_callback(update["callback_query"])


def main():
    api("deleteWebhook")
    api(
        "setMyCommands",
        commands=[
            {"command": "start", "description": "Меню ссылок"},
            {"command": "cancel", "description": "Отменить ввод"},
        ],
    )
    print("bot up", flush=True)
    offset = None
    while True:
        try:
            payload = {"timeout": 25}
            if offset is not None:
                payload["offset"] = offset
            updates = api("getUpdates", **payload) or []
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    dispatch(update)
                except Exception as exc:
                    print("dispatch", exc, flush=True)
        except Exception as exc:
            print("poll", exc, flush=True)
            time.sleep(3)


if __name__ == "__main__":
    main()
