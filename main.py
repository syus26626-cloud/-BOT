import discord
from discord import app_commands
from discord.ext import commands
import time
import logging
import platform
import os
import psutil
import asyncio
from dotenv import load_dotenv

# 1. ログの設定
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger('BotLogger')

load_dotenv()

# 2. インテンツの設定
intents = discord.Intents.default()
intents.message_content = True 

# 3. Botインスタンスの作成
bot = commands.Bot(command_prefix='!', intents=intents)

# Botが起動した時間を記録
BOT_START_TIME = discord.utils.utcnow()


# --- 💡 完璧なView (連打対策・タイムアウト自動処理付き) ---
class SuperPingView(discord.ui.View):
    def __init__(self, bot_instance, author: discord.Member | discord.User):
        super().__init__(timeout=60)
        self.bot = bot_instance
        self.author = author
        self.message = None
        self._cooldown = commands.CooldownMapping.from_cooldown(1, 3.0, commands.BucketType.user)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author.id:
            await interaction.response.send_message("⚠️ このボタンはコマンドを実行した本人のみ操作できます。", ephemeral=True)
            return False
        
        bucket = self._cooldown.get_bucket(interaction.message)
        retry_after = bucket.update_rate_limit()
        if retry_after:
            await interaction.response.send_message(f"⚠️ 連打防止システム: あと {round(retry_after, 1)} 秒待ってから押してください。", ephemeral=True)
            return False
            
        return True

    @discord.ui.button(label="再測定", style=discord.ButtonStyle.success, emoji="🔄")
    async def retry_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        # 応答を保留にしつつ、その通信時間を計測
        start_time = time.time()
        await interaction.response.defer()
        end_time = time.time()
        
        api_ping = round((end_time - start_time) * 1000)
        websocket_ping = round(self.bot.latency * 1000)
        
        embed = await create_ultimate_embed(interaction, api_ping, websocket_ping)
        
        # 【修正】interaction.followup もしくは インタラクション元のメッセージ編集を使用
        # ここでは一番確実な編集用メソッドを使用します
        await interaction.followup.edit_message(message_id=interaction.message.id, embed=embed, view=self)

    @discord.ui.button(label="削除", style=discord.ButtonStyle.secondary, emoji="🗑️")
    async def delete_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            await interaction.message.delete()
        except discord.NotFound:
            pass
        self.stop()

    async def on_timeout(self):
        if self.message:
            for item in self.children:
                item.disabled = True
            try:
                await self.message.edit(view=self)
            except discord.NotFound:
                pass
            except Exception as e:
                logger.error(f"タイムアウト処理中にエラー: {e}")


# --- 💡 超高速・正確なEmbed作成関数 (Async化) ---
async def create_ultimate_embed(interaction: discord.Interaction, api_ping: int, websocket_ping: int) -> discord.Embed:
    if api_ping < 120:
        embed_color = discord.Color.brand_green()
    elif api_ping < 250:
        embed_color = discord.Color.gold()
    else:
        embed_color = discord.Color.brand_red()
        
    embed = discord.Embed(
        title="⚡ System & Network Status",
        description="Botの稼働状況およびホストサーバーのリアルタイム診断結果です。",
        color=embed_color
    )
    
    embed.add_field(name="🌐 API Latency", value=f"```md\n# {api_ping} ms\n```", inline=True)
    embed.add_field(name="🔌 WebSocket", value=f"```md\n# {websocket_ping} ms\n```", inline=True)
    embed.add_field(name="\u200B", value="\u200B", inline=True)
    
    # psutil のブロックを防ぐためスレッド化
    cpu_usage = await asyncio.to_thread(psutil.cpu_percent, interval=0.1)
    ram = psutil.virtual_memory()
    ram_usage = f"{ram.used / (1024**3):.2f} GB / {ram.total / (1024**3):.2f} GB ({ram.percent}%)"
    
    embed.add_field(name="💻 CPU 使用率", value=f"`{cpu_usage}%`", inline=True)
    embed.add_field(name="🧠 RAM 使用量", value=f"`{ram_usage}`", inline=True)
    embed.add_field(name="\u200B", value="\u200B", inline=True)
    
    shard_id = interaction.guild.shard_id if interaction.guild else 0
    uptime_format = discord.utils.format_dt(BOT_START_TIME, style="R")
    
    system_info = (
        f"• **クラスタ環境:** `Shard #{shard_id}`\n"
        f"• **稼働OS:** `{platform.system()} ({platform.release()})`\n"
        f"• **言語環境:** `Python v{platform.python_version()}` | `discord.py v{discord.__version__}`\n"
        f"• **連続稼働時間:** {uptime_format}"
    )
    embed.add_field(name="🛠️ サーバーホストシステム情報", value=system_info, inline=False)
    
    embed.set_footer(text=f"Requested by {interaction.user}", icon_url=interaction.user.display_avatar.url)
    embed.timestamp = discord.utils.utcnow()
    
    return embed


# --- 起動時のイベント ---
@bot.event
async def on_ready():
    logger.info(f'✅ ログイン成功: {bot.user} (ID: {bot.user.id})')
    
    await bot.change_presence(
        status=discord.Status.online,
        activity=discord.CustomActivity(name="📊 /help でコマンド一覧")
    )

    try:
        synced = await bot.tree.sync()
        logger.info(f'🔄 {len(synced)}個のスラッシュコマンドをグローバル同期しました')
    except Exception as e:
        logger.error(f'❌ コマンドの同期に失敗: {e}')


# --- Helpコマンド (スラッシュコマンド) ---
@bot.tree.command(name="help", description="Botのコマンド一覧と使い方を表示します")
@app_commands.describe(hide="自分だけに表示（非公開）にする場合は True、全員に見せる場合は False を選択（デフォルト: True）")
async def help_command(interaction: discord.Interaction, hide: bool = True):
    guild_name = interaction.guild.name if interaction.guild else "DM"
    logger.info(f"▶️ Command /help executed by {interaction.user} in {guild_name} (hide={hide})")

    embed = discord.Embed(
        title="📚 Bot ヘルプメニュー",
        description="現在利用可能なスラッシュコマンドの一覧です。\nすべてのコマンドは `/（スラッシュ）` を入力して選択できます。",
        color=discord.Color.blue()
    )

    embed.add_field(
        name="⚡ `/ping`",
        value="Botの応答速度（レイテンシ）、ホストサーバーのCPUやメモリ使用量、Botの連続起動時間を最高精度で測定・表示します。\n*※再測定ボタン・メッセージ削除ボタンが付属しています。*",
        inline=False
    )
    
    embed.add_field(
        name="📚 `/help`",
        value="現在表示されている、このヘルプメニューを表示します。\n*※他のユーザーの邪魔にならないよう、デフォルトでは自分にしか見えない設定（秘密のメッセージ）で送信されます。*",
        inline=False
    )

    embed.set_footer(text=f"Requested by {interaction.user}", icon_url=interaction.user.display_avatar.url)
    embed.timestamp = discord.utils.utcnow()

    await interaction.response.send_message(embed=embed, ephemeral=hide)


# --- Pingコマンド (スラッシュコマンド) ---
@bot.tree.command(name="ping", description="Botのネットワーク速度、サーバーリソース、Uptimeを最高精度で測定します")
async def ping(interaction: discord.Interaction):
    start_time = time.time()
    # 最初のレスポンスを送信
    await interaction.response.send_message("🔍 システムステータスを読み込み中...", ephemeral=False)
    end_time = time.time()
    
    api_ping = round((end_time - start_time) * 1000)
    websocket_ping = round(bot.latency * 1000)
    
    embed = await create_ultimate_embed(interaction, api_ping, websocket_ping)
    view = SuperPingView(bot, interaction.user)
    
    # 初回メッセージの編集とViewの紐付け
    response_msg = await interaction.edit_original_response(content=None, embed=embed, view=view)
    view.message = response_msg


# --- エラーハンドリング ---
@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    logger.error(f"❌ コマンド実行エラー: {error}")
    error_msg = "⚠️ 内部エラーまたはDiscord APIとの通信エラーが発生しました。"
    try:
        if interaction.response.is_done():
            await interaction.followup.send(error_msg, ephemeral=True)
        else:
            await interaction.response.send_message(error_msg, ephemeral=True)
    except Exception as e:
        logger.error(f"エラー通知の送信に失敗: {e}")


# --- Botの起動 ---
TOKEN = os.getenv('DISCORD_TOKEN') or 'ここにあなたのBotのトークンを貼り付けてください'
bot.run(TOKEN)
