import os
import json
import logging
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters, ConversationHandler
)

logging.basicConfig(level=logging.INFO)
TOKEN = os.environ.get("BOT_TOKEN", "")
DATA_FILE = "tasks.json"

# States
WAITING_TASK_TEXT, WAITING_COMMENT, WAITING_WHO, WAITING_EDIT_TEXT = range(4)

def load():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE) as f:
            return json.load(f)
    return {}

def save(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def get_user_data(user_id):
    data = load()
    uid = str(user_id)
    if uid not in data:
        data[uid] = {"active": [], "wait": [], "done": [], "next_id": 1}
        save(data)
    return data, uid

def today():
    return datetime.now().strftime("%d.%m.%y")

def days_since(date_str):
    try:
        d, m, y = date_str.split(".")
        y = int(y); y = 2000 + y if y < 100 else y
        then = datetime(y, int(m), int(d))
        return (datetime.now() - then).days
    except:
        return 0

def task_line(t, col):
    priority = "🔴 " if t.get("priority") == "urgent" else ""
    text = t["text"]
    line = f"{priority}{text}"
    if t.get("who"):
        line += f"\n   👤 от: {t['who']}"
    if t.get("comment"):
        line += f"\n   💬 {t['comment']}"
    if col == "wait":
        diff = days_since(t.get("waitDate", t["date"]))
        if diff >= 2:
            line += f"\n   ⚠️ ждёт {diff} дн."
    line += f"\n   📅 {t['date']}"
    return line

async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await show_menu(update, ctx)

async def show_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    data, uid = get_user_data(update.effective_user.id)
    ud = data[uid]
    active = len(ud["active"])
    wait = len(ud["wait"])
    done = len(ud["done"])

    overdue = sum(1 for t in ud["wait"] if days_since(t.get("waitDate", t["date"])) >= 2)
    overdue_str = f"  ⚠️ {overdue} просрочено" if overdue else ""

    text = (
        f"📋 *Задачи*\n\n"
        f"🔵 В работе: {active}\n"
        f"🟡 Жду ответа: {wait}{overdue_str}\n"
        f"✅ Выполнено: {done}\n"
    )

    kb = [
        [InlineKeyboardButton(f"🔵 В работе ({active})", callback_data="show_active"),
         InlineKeyboardButton(f"🟡 Жду ответа ({wait})", callback_data="show_wait")],
        [InlineKeyboardButton(f"✅ Выполнено ({done})", callback_data="show_done")],
        [InlineKeyboardButton("➕ Новая задача", callback_data="add_active"),
         InlineKeyboardButton("⏳ Жду ответа", callback_data="add_wait")],
    ]

    if update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")
    else:
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

async def show_col(update: Update, ctx: ContextTypes.DEFAULT_TYPE, col: str):
    q = update.callback_query
    data, uid = get_user_data(q.from_user.id)
    tasks = data[uid][col]
    names = {"active": "🔵 В работе", "wait": "🟡 Жду ответа", "done": "✅ Выполнено"}

    if not tasks:
        kb = [[InlineKeyboardButton("← Назад", callback_data="menu")]]
        await q.edit_message_text(f"{names[col]}\n\nПусто", reply_markup=InlineKeyboardMarkup(kb))
        return

    text = f"{names[col]} ({len(tasks)}):\n\n"
    kb_rows = []

    for t in tasks:
        text += f"• {task_line(t, col)}\n\n"
        if col != "done":
            row = []
            if col == "active":
                row.append(InlineKeyboardButton("✓", callback_data=f"done_{t['id']}_{col}"))
                row.append(InlineKeyboardButton("⏳", callback_data=f"move_{t['id']}_active_wait"))
            else:
                row.append(InlineKeyboardButton("✓", callback_data=f"done_{t['id']}_{col}"))
                row.append(InlineKeyboardButton("▶️", callback_data=f"move_{t['id']}_wait_active"))
            row.append(InlineKeyboardButton("✏️", callback_data=f"edit_{t['id']}_{col}"))
            row.append(InlineKeyboardButton("🗑", callback_data=f"del_{t['id']}_{col}"))
            kb_rows.append(row)

    if col == "done" and tasks:
        kb_rows.append([InlineKeyboardButton("🗑 Очистить всё", callback_data="clear_done")])

    kb_rows.append([InlineKeyboardButton("← Назад", callback_data="menu")])
    await q.edit_message_text(text[:4000], reply_markup=InlineKeyboardMarkup(kb_rows))

async def button(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    d = q.data

    if d == "menu":
        await show_menu(update, ctx)
        return ConversationHandler.END

    if d == "show_active": await show_col(update, ctx, "active"); return
    if d == "show_wait": await show_col(update, ctx, "wait"); return
    if d == "show_done": await show_col(update, ctx, "done"); return

    if d == "add_active":
        ctx.user_data["add_col"] = "active"
        ctx.user_data["new_task"] = {}
        await q.edit_message_text("Напиши текст новой задачи:")
        return WAITING_TASK_TEXT

    if d == "add_wait":
        ctx.user_data["add_col"] = "wait"
        ctx.user_data["new_task"] = {}
        await q.edit_message_text("Напиши текст задачи:")
        return WAITING_TASK_TEXT

    if d.startswith("done_"):
        _, tid, col = d.split("_", 2)
        data, uid = get_user_data(q.from_user.id)
        tid = int(tid)
        t = next((x for x in data[uid][col] if x["id"] == tid), None)
        if t:
            data[uid][col] = [x for x in data[uid][col] if x["id"] != tid]
            t["doneDate"] = today()
            t["doneAt"] = datetime.now().timestamp()
            data[uid]["done"].insert(0, t)
            save(data)
        await show_menu(update, ctx)
        return

    if d.startswith("move_"):
        parts = d.split("_")
        tid, frm, to = int(parts[1]), parts[2], parts[3]
        data, uid = get_user_data(q.from_user.id)
        t = next((x for x in data[uid][frm] if x["id"] == tid), None)
        if t:
            data[uid][frm] = [x for x in data[uid][frm] if x["id"] != tid]
            t["waitDate"] = today()
            data[uid][to].insert(0, t)
            save(data)
        col = to
        await show_col(update, ctx, col)
        return

    if d.startswith("del_"):
        _, tid, col = d.split("_", 2)
        data, uid = get_user_data(q.from_user.id)
        data[uid][col] = [x for x in data[uid][col] if x["id"] != int(tid)]
        save(data)
        await show_col(update, ctx, col)
        return

    if d == "clear_done":
        data, uid = get_user_data(q.from_user.id)
        data[uid]["done"] = []
        save(data)
        await show_menu(update, ctx)
        return

    if d.startswith("edit_"):
        _, tid, col = d.split("_", 2)
        ctx.user_data["edit_id"] = int(tid)
        ctx.user_data["edit_col"] = col
        data, uid = get_user_data(q.from_user.id)
        t = next((x for x in data[uid][col] if x["id"] == int(tid)), None)
        if t:
            ctx.user_data["edit_task"] = t
            await q.edit_message_text(
                f"Редактируешь:\n_{t['text']}_\n\nНапиши новый текст (или /skip чтобы не менять):",
                parse_mode="Markdown"
            )
            return WAITING_EDIT_TEXT

    if d.startswith("pri_"):
        pri = d.split("_")[1]
        ctx.user_data["new_task"]["priority"] = pri
        col = ctx.user_data["add_col"]
        if col == "wait":
            await q.edit_message_text("От кого ждёшь? (или /skip):")
            return WAITING_WHO
        else:
            await _save_new_task(update, ctx, q.from_user.id)
            await show_menu(update, ctx)
            return ConversationHandler.END

async def received_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    ctx.user_data["new_task"]["text"] = text
    kb = [[
        InlineKeyboardButton("обычно", callback_data="pri_normal"),
        InlineKeyboardButton("🔴 срочно", callback_data="pri_urgent")
    ]]
    await update.message.reply_text("Приоритет:", reply_markup=InlineKeyboardMarkup(kb))
    return WAITING_COMMENT

async def received_comment(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    # This state is now handled via priority buttons → skip
    return WAITING_COMMENT

async def received_who(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if text != "/skip":
        ctx.user_data["new_task"]["who"] = text
    uid = update.effective_user.id
    await _save_new_task(update, ctx, uid)
    await show_menu(update, ctx)
    return ConversationHandler.END

async def skip_who(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    await _save_new_task(update, ctx, uid)
    await show_menu(update, ctx)
    return ConversationHandler.END

async def _save_new_task(update, ctx, uid):
    data, user_uid = get_user_data(uid)
    nt = ctx.user_data.get("new_task", {})
    col = ctx.user_data.get("add_col", "active")
    task = {
        "id": data[user_uid]["next_id"],
        "text": nt.get("text", ""),
        "comment": nt.get("comment", ""),
        "who": nt.get("who", ""),
        "priority": nt.get("priority", "normal"),
        "date": today(),
        "waitDate": today(),
    }
    data[user_uid]["next_id"] += 1
    data[user_uid][col].insert(0, task)
    save(data)
    ctx.user_data["new_task"] = {}

async def received_edit(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if text != "/skip":
        tid = ctx.user_data["edit_id"]
        col = ctx.user_data["edit_col"]
        data, uid = get_user_data(update.effective_user.id)
        t = next((x for x in data[uid][col] if x["id"] == tid), None)
        if t:
            t["text"] = text
            save(data)
    await show_menu(update, ctx)
    return ConversationHandler.END

async def cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await show_menu(update, ctx)
    return ConversationHandler.END

def main():
    app = Application.builder().token(TOKEN).build()

    conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(button)],
        states={
            WAITING_TASK_TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, received_text)],
            WAITING_COMMENT: [CallbackQueryHandler(button)],
            WAITING_WHO: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, received_who),
                CommandHandler("skip", skip_who)
            ],
            WAITING_EDIT_TEXT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, received_edit),
                CommandHandler("skip", cancel)
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel), CommandHandler("start", start)],
        per_message=False,
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(conv)
    app.run_polling()

if __name__ == "__main__":
    main()
