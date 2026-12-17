with open("bot_basic_premium.py", "r", encoding="utf-8") as f:
    content = f.read()

# Remove unused imports from top
content = content.replace("import os\n", "", 1)
content = content.replace("import asyncio\n", "", 1)
content = content.replace("import traceback\n", "", 1)
content = content.replace("import html\n", "", 1)

# Remove inline imports
content = content.replace("    import asyncio\n", "")
content = content.replace("    import os\n", "")

handler_code = """
# ─────────────────────────────────────────────────────────────────────────────
# GLOBAL ERROR HANDLER
# ─────────────────────────────────────────────────────────────────────────────
import traceback
import html

async def global_error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    logger.error("Exception while handling an update:", exc_info=context.error)
    
    if update and update.effective_message:
        text = "⚠️ Maaf, terjadi kesalahan internal pada server kami saat memproses permintaanmu. Silakan lapor ke admin atau coba lagi nanti."
        try:
            await update.effective_message.reply_text(text)
        except Exception:
            pass
            
    if config.ADMIN_GROUP_CHAT_ID:
        try:
            tb_list = traceback.format_exception(None, context.error, getattr(context.error, "__traceback__", None))
            tb_string = "".join(tb_list)
            
            user_id = update.effective_user.id if update and update.effective_user else "Unknown"
            username = f"@{update.effective_user.username}" if update and update.effective_user and update.effective_user.username else ""
            
            message = (
                f"🔴 <b>BOT ERROR ALERT</b>\\n\\n"
                f"<b>Bot:</b> Basic/Premium\\n"
                f"<b>User:</b> <code>{user_id}</code> {username}\\n\\n"
                f"<b>Error:</b>\\n"
                f"<pre><code class='language-python'>{html.escape(tb_string[-3000:])}</code></pre>"
            )
            await context.bot.send_message(
                chat_id=config.ADMIN_GROUP_CHAT_ID,
                text=message,
                parse_mode="HTML"
            )
        except Exception as e:
            logger.error(f"Gagal mengirim notif error ke admin: {e}")

# ──────────────────────────────────────────────────────────────────
# main()
"""

content = content.replace("# ──────────────────────────────────────────────────────────────────\n# main()", handler_code)

content = content.replace("app.add_handler(CallbackQueryHandler(menu_button_handler))\n\n    print", "app.add_handler(CallbackQueryHandler(menu_button_handler))\n\n    # Register error handler\n    app.add_error_handler(global_error_handler)\n\n    print")

with open("bot_basic_premium.py", "w", encoding="utf-8") as f:
    f.write(content)
