import hmac
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

TOKEN = os.environ["BOT_TOKEN"]
DATA = Path(os.environ.get("TAPLINK_DATA", "/var/www/dzb/data/taplink.js"))
ALLOWED_PATH = Path(os.environ.get("ALLOWED_FILE", "/opt/dzb-bot/allowed_ids"))
BACKUP = Path(os.environ.get("TAPLINK_BACKUP", "/opt/dzb-bot/taplink.js.bak"))
SITE = os.environ.get("SITE_URL", "https://dzhambuev.ru/")
API = "https://api.telegram.org/bot" + TOKEN + "/"

MENU = {
    "keyboard": [
        [{"text": "Отобразить ссылки"}],
        [{"text": "Добавить ссылку"}],
        [{"text": "Отмена"}],
    ],
    "resize_keyboard": True,
    "is_persistent": True,
}

FIELDS = {
    "l": {
        "name": "Название",
        "hint": "До 80 знаков. Так ссылка подписана на сайте.",
        "placeholder": "Новое название",
    },
    "m": {
        "name": "Метка",
        "hint": "Короткое слово, например «афиша». До 40 знаков.\n«-» уберёт метку.",
        "placeholder": "Новая метка",
    },
    "d": {
        "name": "Текст",
        "hint": "Строка под ссылкой. До 500 знаков.\n«-» очистит текст.",
        "placeholder": "Новый текст",
    },
    "h": {
        "name": "Адрес",
        "hint": "Полный адрес, с https://, без пробелов.",
        "placeholder": "Новый адрес",
    },
    "o": {
        "name": "Порядок",
        "hint": "Целое число. Меньше — выше в списке.",
        "placeholder": "Новый порядок",
    },
}

ADD_STEPS = (
    ("label", "l"),
    ("meta", "m"),
    ("description", "d"),
    ("href", "h"),
)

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


def esc(value):
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def quote(value):
    text = value or "пусто"
    if "\n" in text or len(text) > 90:
        return f"<pre>{esc(text)}</pre>"
    return f"<code>{esc(text)}</code>"


def send(chat, text, markup=None):
    payload = {
        "chat_id": chat,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if markup:
        payload["reply_markup"] = markup
    return api("sendMessage", **payload)


def edit_or_send(chat, mid, text, markup):
    keyboard = markup if markup is not None else {"inline_keyboard": []}
    try:
        return api(
            "editMessageText",
            chat_id=chat,
            message_id=mid,
            text=text,
            parse_mode="HTML",
            disable_web_page_preview=True,
            reply_markup=keyboard,
        )
    except Exception as exc:
        print("edit", exc, flush=True)
        return send(chat, text, markup)


def delete_message(chat, mid):
    if not mid:
        return
    try:
        api("deleteMessage", chat_id=chat, message_id=mid)
    except Exception:
        pass


def ack(cq, text=None):
    payload = {"callback_query_id": cq["id"]}
    if text:
        payload["text"] = text
    api("answerCallbackQuery", **payload)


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


def read_allowed():
    if not ALLOWED_PATH.exists():
        return set()
    found = set()
    for line in ALLOWED_PATH.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if raw.isdigit():
            found.add(int(raw))
    return found


def is_allowed(user):
    return user in read_allowed()


def grant(user):
    found = read_allowed()
    found.add(user)
    ALLOWED_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = ALLOWED_PATH.with_suffix(".tmp")
    tmp.write_text("".join(f"{item}\n" for item in sorted(found)), encoding="utf-8")
    tmp.replace(ALLOWED_PATH)


def password_matches(text):
    secret = os.environ.get("ADMIN_PASSWORD") or ""
    if not secret or not text:
        return False
    return hmac.compare_digest(text, secret)


def ask_password(chat, error=None):
    sess = SESS.get(chat) or {}
    sess["mode"] = "auth"
    SESS[chat] = sess
    head = f"{esc(error)}\n\n" if error else ""
    push_prompt(
        chat,
        sess,
        head + "<b>Вход</b>\nПришли пароль.\nВерный пароль открывает бота навсегда, второй раз он не спросит.",
        "Пароль",
    )


def field_value(item, key):
    if key == "l":
        return item.get("label") or ""
    if key == "m":
        return item.get("meta") or ""
    if key == "d":
        return item.get("description") or ""
    if key == "h":
        return item.get("href") or ""
    if key == "o":
        order = item.get("order")
        return str(order if isinstance(order, int) else 0)
    return ""


def clip(value, limit):
    text = " ".join((value or "пусто").split())
    if len(text) <= limit:
        return text
    if limit < 2:
        return text[:limit]
    return text[: limit - 1] + "…"


def button_label(title, value, active):
    prefix = "• " if active else ""
    room = 60 - len(prefix) - len(title) - 2
    if room < 8:
        room = 8
    return f"{prefix}{title}: {clip(value, room)}"


def site_example(active=None):
    def slot(key, title):
        if active == key:
            return title + " ←"
        return title

    block = (
        f"01  {slot('l', 'Название')}\n"
        f"    {slot('m', 'Метка')}\n"
        f"    {slot('d', 'Текст')}          →\n"
        f"    {slot('h', 'Адрес')}\n"
        f"    {slot('o', 'Порядок')}"
    )
    return "<b>Пример строки на сайте</b>\n<pre>" + esc(block) + "</pre>"


def card_text(index, item, waiting=None):
    state = "видна на сайте" if item.get("enabled", True) else "скрыта с сайта"
    lines = [
        f"<b>{index:02d} · {esc(item.get('label') or 'без названия')}</b>",
        esc(state),
    ]
    if waiting:
        lines.append("")
        lines.append(f"Жду новое значение: <b>{esc(waiting)}</b>")
    lines.append("")
    for key in ("l", "m", "o", "d", "h"):
        name = FIELDS[key]["name"]
        mark = "→ " if waiting == name else ""
        lines.append(f"<b>{mark}{name}</b>")
        lines.append(quote(field_value(item, key)))
    return "\n".join(lines)


def field_key_by_name(name):
    for key, meta in FIELDS.items():
        if meta["name"] == name:
            return key
    return None


def editor_text(index, item, waiting=None):
    return card_text(index, item, waiting) + "\n\n" + site_example(field_key_by_name(waiting))


def editor_kb(item, active=None):
    link_id = item["id"]
    rows = []
    for key in ("l", "m", "d", "h", "o"):
        name = FIELDS[key]["name"]
        rows.append([{
            "text": button_label(name, field_value(item, key), active == name),
            "callback_data": f"e:{link_id}:{key}",
        }])
    flag = "Скрыть с сайта" if item.get("enabled", True) else "Показать на сайте"
    rows.append([{"text": flag, "callback_data": f"t:{link_id}"}])
    rows.append([
        {"text": "Удалить", "callback_data": f"d:{link_id}"},
        {"text": "К списку", "callback_data": "list"},
    ])
    return {"inline_keyboard": rows}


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
            return "Текст до 500 знаков."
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


def clear_session(chat):
    sess = SESS.pop(chat, None)
    if sess:
        delete_message(chat, sess.get("prompt_id"))
    return sess


def push_prompt(chat, sess, text, placeholder):
    delete_message(chat, sess.get("prompt_id"))
    msg = send(
        chat,
        text,
        {"force_reply": True, "input_field_placeholder": placeholder[:64]},
    )
    sess["prompt_id"] = msg["message_id"]
    return msg


def edit_prompt(item, key, error=None):
    meta = FIELDS[key]
    current = field_value(item, key)
    head = f"{esc(error)}\n\n" if error else ""
    return (
        f"{head}"
        f"{site_example(key)}\n\n"
        f"<b>{esc(meta['name'])}</b>\n"
        f"Сейчас:\n{quote(current)}\n\n"
        f"{esc(meta['hint'])}\n\n"
        f"Пришли новое значение.\n"
        f"/cancel — оставить как было."
    )


def add_prompt(sess, error=None):
    step = sess["step"]
    draft = sess["draft"]
    index = 0
    for pos, (name, _key) in enumerate(ADD_STEPS, 1):
        if name == step:
            index = pos
    key = dict(ADD_STEPS)[step]
    meta = FIELDS[key]
    done = []
    captured = (
        ("label", "l"),
        ("meta", "m"),
        ("description", "d"),
    )
    for name, field_key in captured:
        if name in draft:
            done.append(f"{FIELDS[field_key]['name']}: {quote(draft[name])}")
    filled = ""
    if done:
        filled = "<b>Уже заполнено</b>\n" + "\n".join(done) + "\n\n"
    head = f"{esc(error)}\n\n" if error else ""
    return (
        f"{head}"
        f"{site_example(key)}\n\n"
        f"<b>Новая ссылка · шаг {index} из 4</b>\n"
        f"<b>{esc(meta['name'])}</b>\n\n"
        f"{filled}"
        f"{esc(meta['hint'])}\n\n"
        f"Пришли значение.\n"
        f"/cancel — отменить."
    )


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
            "<b>Ссылок пока нет</b>\nНажми «Добавить ссылку».",
            {"inline_keyboard": [[{"text": "Добавить ссылку", "callback_data": "add"}]]},
        )
        return
    send(
        chat,
        f"<b>Ссылки · {len(links)}</b>\n"
        f"У каждой карточки свои поля. «Изменить» открывает правку.\n"
        f"Сайт: {esc(SITE)}",
        MENU,
    )
    for index, item in enumerate(links, 1):
        send(
            chat,
            card_text(index, item),
            {"inline_keyboard": [[
                {"text": "Изменить", "callback_data": f"o:{item['id']}"},
            ]]},
        )


def open_editor(chat, mid, link_id, waiting=None):
    try:
        _, links = bundle()
    except Exception:
        send(chat, "Не смог прочитать файл ссылок.")
        return None
    index, item = find(links, link_id)
    if not item:
        edit_or_send(chat, mid, "Этой ссылки уже нет.", None)
        return None
    edit_or_send(chat, mid, editor_text(index, item, waiting), editor_kb(item, waiting))
    return item


def start_add(chat):
    sess = {"mode": "add", "step": "label", "draft": {}}
    SESS[chat] = sess
    push_prompt(chat, sess, add_prompt(sess), FIELDS["l"]["placeholder"])


def begin_edit(chat, mid, link_id, key):
    previous = SESS.get(chat)
    if previous and previous.get("prompt_id"):
        delete_message(chat, previous["prompt_id"])
    try:
        _, links = bundle()
    except Exception:
        send(chat, "Не смог прочитать файл ссылок.")
        return
    index, item = find(links, link_id)
    if not item:
        edit_or_send(chat, mid, "Этой ссылки уже нет.", None)
        return
    name = FIELDS[key]["name"]
    edit_or_send(chat, mid, editor_text(index, item, name), editor_kb(item, name))
    sess = {"mode": "edit", "id": link_id, "key": key, "card_id": mid}
    SESS[chat] = sess
    push_prompt(chat, sess, edit_prompt(item, key), FIELDS[key]["placeholder"])


def menu_text(opened):
    title = "<b>Открыто</b>" if opened else "<b>Меню на месте</b>"
    note = "Пароль больше не спрошу.\n\n" if opened else ""
    return (
        f"{title}\n"
        f"{note}"
        "Отобразить ссылки — карточка каждой ссылки.\n"
        "В карточке нажми поле: бот покажет, что там сейчас, и будет ждать новое значение.\n"
        "Добавить ссылку — четыре шага: название, метка, текст, адрес.\n"
        "Отмена — выйти из ввода и ничего не менять.\n\n"
        f"Сайт: {esc(SITE)}"
    )


def on_start(chat):
    send(chat, menu_text(False), MENU)


def handle_login(chat, user, text, message_id):
    secret = os.environ.get("ADMIN_PASSWORD") or ""
    if not secret:
        send(chat, "Пароль на сервере ещё не задан.")
        return
    if text and password_matches(text):
        delete_message(chat, message_id)
        grant(user)
        clear_session(chat)
        send(chat, menu_text(True), MENU)
        return
    if text and not text.startswith("/"):
        delete_message(chat, message_id)
        ask_password(chat, "Неверный пароль.")
        return
    ask_password(chat)


def take_add(chat, text, sess):
    step = sess["step"]
    draft = sess["draft"]
    if step == "label":
        if not text or len(text) > 80:
            push_prompt(chat, sess, add_prompt(sess, "Название нужно, до 80 знаков."), FIELDS["l"]["placeholder"])
            return
        draft["label"] = text
        sess["step"] = "meta"
        push_prompt(chat, sess, add_prompt(sess), FIELDS["m"]["placeholder"])
        return
    if step == "meta":
        if text != "-" and len(text) > 40:
            push_prompt(chat, sess, add_prompt(sess, "Метка до 40 знаков."), FIELDS["m"]["placeholder"])
            return
        draft["meta"] = "" if text == "-" else text
        sess["step"] = "description"
        push_prompt(chat, sess, add_prompt(sess), FIELDS["d"]["placeholder"])
        return
    if step == "description":
        if text != "-" and len(text) > 500:
            push_prompt(chat, sess, add_prompt(sess, "Текст до 500 знаков."), FIELDS["d"]["placeholder"])
            return
        draft["description"] = "" if text == "-" else text
        sess["step"] = "href"
        push_prompt(chat, sess, add_prompt(sess), FIELDS["h"]["placeholder"])
        return
    err = check_href(text)
    if err:
        push_prompt(chat, sess, add_prompt(sess, err), FIELDS["h"]["placeholder"])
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
    clear_session(chat)
    index, _ = find(links, item["id"])
    send(chat, f"<b>Добавил</b>\n{esc(item['label'])} уже на сайте.", MENU)
    send(chat, editor_text(index or len(links), item), editor_kb(item))


def take_edit(chat, text, sess):
    try:
        data, links = bundle()
    except Exception:
        send(chat, "Не смог прочитать файл ссылок.")
        return
    index, item = find(links, sess["id"])
    if not item:
        clear_session(chat)
        send(chat, "Этой ссылки уже нет.", MENU)
        return
    key = sess["key"]
    before = field_value(item, key)
    err = apply_field(item, key, text)
    if err:
        push_prompt(chat, sess, edit_prompt(item, key, err), FIELDS[key]["placeholder"])
        return
    after = field_value(item, key)
    name = FIELDS[key]["name"]
    if before == after:
        card_id = sess.get("card_id")
        clear_session(chat)
        if card_id:
            open_editor(chat, card_id, sess["id"])
        send(chat, f"<b>{esc(name)}</b>\nОставил как было:\n{quote(before)}", MENU)
        return
    persist(data, links)
    _, links = bundle()
    index, item = find(links, sess["id"])
    card_id = sess.get("card_id")
    clear_session(chat)
    if item and card_id:
        edit_or_send(chat, card_id, editor_text(index, item), editor_kb(item))
    elif item:
        send(chat, editor_text(index, item), editor_kb(item))
    send(
        chat,
        f"<b>{esc(name)}</b>\nБыло:\n{quote(before)}\nСтало:\n{quote(after)}",
        MENU,
    )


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
    if not is_allowed(user):
        handle_login(chat, user, text, msg.get("message_id"))
        return
    if text.startswith("/start"):
        clear_session(chat)
        on_start(chat)
        return
    if text in ("/cancel", "Отмена"):
        sess = clear_session(chat)
        if sess and sess.get("mode") == "edit" and sess.get("card_id"):
            open_editor(chat, sess["card_id"], sess["id"])
            send(chat, "Оставил как было.", MENU)
            return
        send(chat, "Отменил.", MENU)
        return
    if text == "Отобразить ссылки":
        clear_session(chat)
        show_all(chat)
        return
    if text == "Добавить ссылку":
        clear_session(chat)
        start_add(chat)
        return
    if text.startswith("/"):
        send(chat, "Кнопки снизу: список, новая ссылка или отмена.", MENU)
        return
    if not text:
        send(chat, "Нужен текст.")
        return
    sess = SESS.get(chat)
    if not sess:
        send(chat, "Кнопки снизу: список, новая ссылка или отмена.", MENU)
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
        ack(cq)
        return
    user = (cq.get("from") or {}).get("id")
    chat = chat_obj.get("id")
    mid = msg.get("message_id")
    data = cq.get("data") or ""
    if chat is None or not is_allowed(user):
        ack(cq, "Сначала пришли пароль")
        return
    if data == "list":
        ack(cq)
        clear_session(chat)
        edit_or_send(chat, mid, "Список ниже.", None)
        show_all(chat)
        return
    if data == "add":
        ack(cq, "Четыре шага, по одному сообщению")
        clear_session(chat)
        start_add(chat)
        return
    parts = data.split(":")
    kind = parts[0]
    if len(parts) < 2:
        ack(cq)
        return
    link_id = parts[1]
    if kind == "o":
        ack(cq)
        clear_session(chat)
        open_editor(chat, mid, link_id)
        return
    if kind == "e" and len(parts) == 3 and parts[2] in FIELDS:
        ack(cq, "Сверху текущее значение, жду новое")
        begin_edit(chat, mid, link_id, parts[2])
        return
    if kind == "t":
        try:
            stored, links = bundle()
        except Exception:
            ack(cq)
            send(chat, "Не смог прочитать файл ссылок.")
            return
        index, item = find(links, link_id)
        if not item:
            ack(cq)
            edit_or_send(chat, mid, "Этой ссылки уже нет.", None)
            return
        item["enabled"] = not item.get("enabled", True)
        persist(stored, links)
        state = "Снова на сайте" if item.get("enabled", True) else "Скрыл с сайта"
        ack(cq, state)
        edit_or_send(chat, mid, editor_text(index, item), editor_kb(item))
        return
    if kind == "d":
        ack(cq)
        try:
            _, links = bundle()
        except Exception:
            send(chat, "Не смог прочитать файл ссылок.")
            return
        index, item = find(links, link_id)
        if not item:
            edit_or_send(chat, mid, "Этой ссылки уже нет.", None)
            return
        edit_or_send(
            chat,
            mid,
            "<b>Удалить эту ссылку?</b>\n\n" + card_text(index, item),
            {"inline_keyboard": [[
                {"text": "Удалить", "callback_data": f"y:{link_id}"},
                {"text": "Оставить", "callback_data": f"n:{link_id}"},
            ]]},
        )
        return
    if kind == "y":
        try:
            stored, links = bundle()
        except Exception:
            ack(cq)
            send(chat, "Не смог прочитать файл ссылок.")
            return
        _, item = find(links, link_id)
        if not item:
            ack(cq)
            edit_or_send(chat, mid, "Этой ссылки уже нет.", None)
            return
        label = item.get("label") or "ссылку"
        links = [row for row in links if row.get("id") != link_id]
        persist(stored, links)
        clear_session(chat)
        ack(cq, "Удалил")
        edit_or_send(chat, mid, f"<b>Удалил</b>\n{esc(label)}", None)
        return
    if kind == "n":
        ack(cq, "Оставил")
        open_editor(chat, mid, link_id)
        return
    ack(cq)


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
