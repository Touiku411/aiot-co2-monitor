import os
import asyncio
import discord
import requests

from discord import app_commands
from dotenv import load_dotenv
from pathlib import Path

from src.ask_llm import ask_air_quality
from src.trend import analyze_trend
from src.chart import generate_chart

from src.scene_llm import generate_scene
from src.scene_config import save_scene

chart_lock = asyncio.Lock()
ask_lock = asyncio.Lock()

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

TOKEN = os.environ["DISCORD_BOT_TOKEN"]
GUILD_ID = int(os.environ["DISCORD_GUILD_ID"])

API_URL = "http://127.0.0.1:8765/api/status"
GUILD = discord.Object(id=GUILD_ID)


class CO2Bot(discord.Client):

    def __init__(self):
        super().__init__(
            intents=discord.Intents.default()
        )

        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        await self.tree.sync(guild=GUILD)
        print("[BOT] Slash commands 已同步")


bot = CO2Bot()


def get_status():
    response = requests.get(API_URL, timeout=3)
    response.raise_for_status()
    return response.json()


def format_value(value, digits=0):
    if value is None:
        return "無資料"

    return f"{value:.{digits}f}"


@bot.event
async def on_ready():
    print(f"[BOT] 已登入：{bot.user}")


@bot.tree.command(
    name="status",
    description="查詢目前的室內環境與風扇狀態",
    guild=GUILD
)
async def status(interaction: discord.Interaction):

    await interaction.response.defer(thinking=True)

    try:
        result = await asyncio.to_thread(get_status)

    except (requests.RequestException, ValueError):
        await interaction.followup.send(
            "無法取得感測資料，請確認主程式及 Web API 已啟動。"
        )
        return

    data = result["latest"]

    if data is None:
        await interaction.followup.send(
            "目前正在等待感測器資料。"
        )
        return

    fan_status = "運轉中" if data["fan_on"] else "停止"

    if result.get("demo"):
        title = "模擬環境監測資料"
    elif result["fresh"]:
        title = "即時環境監測"
    else:
        title = "最後一次監測（資料已逾時）"

    embed = discord.Embed(
        title=title,
        color=discord.Color.teal()
        if result["fresh"] else discord.Color.orange()
    )

    embed.add_field(
        name="CO₂ 濃度",
        value=f"{format_value(data['co2'])} ppm",
        inline=True
    )

    embed.add_field(
        name="溫度",
        value=f"{format_value(data['temperature'], 1)} °C",
        inline=True
    )

    embed.add_field(
        name="濕度",
        value=f"{format_value(data['humidity'], 1)} %",
        inline=True
    )

    embed.add_field(
        name="風扇狀態",
        value=fan_status,
        inline=True
    )

    embed.add_field(
        name="感測時間",
        value=data["timestamp"],
        inline=False
    )

    embed.set_footer(
        text="Raspberry Pi 5 | SCD40 | AIoT Monitor"
    )

    await interaction.followup.send(embed=embed)


@bot.tree.command(
    name="ask",
    description="詢問 AI 目前的空氣品質及改善建議",
    guild=GUILD,
)
@app_commands.describe(question="你想詢問的問題")
async def ask(interaction: discord.Interaction, question: str):

    if len(question) > 300:
        await interaction.response.send_message(
            "請將問題限制在300字以內。",
            ephemeral=True,
        )
        return

    await interaction.response.defer(thinking=True)

    if ask_lock.locked():
        await interaction.followup.send(
            "AI 正在處理其他問題，請稍後再試。"
        )
        return

    async with ask_lock:
        try:
            data = await asyncio.to_thread(get_status)

            if data["latest"] is None or not data["fresh"]:
                await interaction.followup.send(
                    "目前沒有有效的即時感測資料。"
                )
                return

            answer = await asyncio.to_thread(
                ask_air_quality, question, data
            )

            embed = discord.Embed(
                title="AI 空氣品質助手",
                description=answer[:3500] or "AI 未回傳內容。",
                color=discord.Color.blue(),
            )

            embed.add_field(
                name="問題",
                value=question,
                inline=False,
            )

            embed.add_field(
                name="參考 CO₂ 濃度",
                value=f"{data['latest']['co2']} ppm",
            )

            mode = "模擬資料" if data.get("demo") else "實際感測"

            embed.set_footer(
                text=f"{mode} | Ollama | {data['latest']['timestamp']}"
            )

            await interaction.followup.send(embed=embed)

        except (requests.RequestException, ValueError, KeyError) as e:
            print(f"[ASK] 執行失敗：{e}")

            await interaction.followup.send(
                "AI 分析失敗，請確認 Web API 和 Ollama 已啟動。"
            )


@bot.tree.command(
    name="trend",
    description="查詢CO2變化趨勢與預測",
    guild=GUILD,
)
async def trend(interaction: discord.Interaction):

    await interaction.response.defer(thinking=True)

    try:
        data = await asyncio.to_thread(get_status)

        if data["latest"] is None or not data["fresh"]:
            await interaction.followup.send("目前沒有有效感測資料。")
            return

        result = analyze_trend(data)

        if result is None:
            await interaction.followup.send(
                "歷史感測資料不足，請稍後再查詢。"
            )
            return

        color = {
            "上升": discord.Color.orange(),
            "下降": discord.Color.green(),
            "平穩": discord.Color.blue(),
        }[result["direction"]]

        embed = discord.Embed(
            title="CO₂ 趨勢分析",
            color=color,
        )

        embed.add_field(
            name="目前濃度",
            value=f"{result['co2']} ppm",
        )

        embed.add_field(
            name="變化趨勢",
            value=result["direction"],
        )

        embed.add_field(
            name="平均變化速率",
            value=f"{result['slope']:+.1f} ppm/min",
            inline=False,
        )

        embed.add_field(
            name="預估達到 1000 ppm",
            value=result["forecast"],
            inline=False,
        )

        embed.add_field(
            name="風扇狀態",
            value="運轉中" if result["fan_on"] else "停止",
        )

        embed.add_field(
            name="分析樣本",
            value=f"{result['sample_count']} 筆",
        )

        mode = "模擬資料" if data.get("demo") else "實際感測"

        embed.set_footer(
            text=f"{mode} | 線性迴歸 | 最近3分鐘"
        )

        await interaction.followup.send(embed=embed)

    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"[TREND] 分析失敗：{e}")
        await interaction.followup.send("無法取得趨勢資料。")

@bot.tree.command(
    name="chart",
    description="查看CO2歷史濃度及風扇狀態圖表",
    guild=GUILD,
)
@app_commands.describe(minutes="查詢最近幾分鐘的資料（1～30）")
async def chart(
    interaction: discord.Interaction,
    minutes: int = 10,
):

    if not 1 <= minutes <= 30:
        await interaction.response.send_message(
            "請輸入1～30分鐘。",
            ephemeral=True,
        )
        return

    await interaction.response.defer(thinking=True)

    if chart_lock.locked():
        await interaction.followup.send("正在產生其他圖表，請稍後再試。")
        return

    async with chart_lock:
        try:
            data = await asyncio.to_thread(get_status)

            image = await asyncio.to_thread(
                generate_chart, data, minutes
            )

            if image is None:
                await interaction.followup.send("目前歷史資料不足。")
                return

            file = discord.File(
                image,
                filename="co2_chart.png",
            )

            embed = discord.Embed(
                title=f"CO₂ 歷史監控（最近 {minutes} 分鐘內）",
                color=discord.Color.blue(),
            )

            embed.set_image(
                url="attachment://co2_chart.png"
            )

            mode = "模擬資料" if data.get("demo") else "實際感測"
            freshness = "即時更新" if data["fresh"] else "資料已逾時"

            embed.set_footer(
                text=f"{mode} | {freshness} | Matplotlib"
            )

            await interaction.followup.send(
                embed=embed,
                file=file,
            )

        except Exception as e:
            print(f"[CHART] 圖表產生失敗：{e}")

            await interaction.followup.send("圖表產生失敗。")

class SceneConfirm(discord.ui.View):

    def __init__(self, owner_id, scene):
        super().__init__(timeout=180)

        self.owner_id = owner_id
        self.scene = scene
        self.used = False

    async def interaction_check(self, interaction):

        allowed = (
            interaction.user.id == self.owner_id
            and interaction.permissions.manage_guild
        )

        if not allowed:
            await interaction.response.send_message(
                "你沒有權限操作此設定。",
                ephemeral=True,
            )

        return allowed

    @discord.ui.button(
        label="確認設定",
        style=discord.ButtonStyle.success,
    )
    async def confirm(self, interaction, button):

        if self.used:
            await interaction.response.send_message(
                "此設定已處理。",
                ephemeral=True,
            )
            return

        self.used = True
        await interaction.response.defer()

        try:
            await asyncio.to_thread(save_scene, self.scene)

            await interaction.edit_original_response(
                content="場景已儲存，監控系統將於下一筆有效取樣時自動套用。",
                view=None,
            )

        except (OSError, ValueError):
            await interaction.edit_original_response(
                content="場景儲存失敗。",
                view=None,
            )

        self.stop()

    @discord.ui.button(
        label="取消",
        style=discord.ButtonStyle.secondary,
    )
    async def cancel(self, interaction, button):

        self.used = True

        await interaction.response.edit_message(
            content="已取消場景設定。",
            view=None,
        )

        self.stop()

@bot.tree.command(
    name="create_scene",
    description="透過 AI 與知識庫建立環境控制場景",
    guild=GUILD,
)
@app_commands.describe(
    description="描述使用環境與控制需求"
)
async def create_scene(
    interaction: discord.Interaction,
    description: str,
):

    # 權限檢查
    if not interaction.permissions.manage_guild:
        await interaction.response.send_message(
            "只有管理員可以建立控制場景。",
            ephemeral=True,
        )
        return

    # 輸入檢查
    if not description.strip() or len(description) > 300:
        await interaction.response.send_message(
            "請輸入1～300字的環境描述。",
            ephemeral=True,
        )
        return

    await interaction.response.defer(
        thinking=True,
        ephemeral=True,
    )

    # 避免同時執行多個 LLM 任務
    if ask_lock.locked():
        await interaction.followup.send(
            "AI 正在處理其他問題，請稍後再試。"
        )
        return

    async with ask_lock:

        try:
            print("[SCENE] 開始分析場景")

            result = await asyncio.to_thread(
                generate_scene,
                description,
            )

            # 資訊不足
            if result["status"] == "clarify":

                embed = discord.Embed(
                    title="需要補充場景資訊",
                    description=result.get(
                        "question",
                        "請補充環境用途及控制需求。",
                    ),
                    color=discord.Color.orange(),
                )

                await interaction.followup.send(
                    embed=embed
                )
                return

            if result["status"] != "propose":
                raise ValueError("未知的場景生成狀態")

            scene = result["scene"]

            # 建立 Discord Embed
            embed = discord.Embed(
                title=scene["name"],
                description=description,
                color=discord.Color.blue(),
            )

            fields = {
                "啟動門檻":
                    f"{scene['co2_high']} ppm",

                "停止門檻":
                    f"{scene['co2_low']} ppm",

                "控制延遲":
                    f"{scene['control_delay']} 秒",

                "預測窗口":
                    f"{scene['prediction_window_seconds']} 秒",

                "提前排風距離":
                    f"{scene['prediction_lead_ppm']} ppm",

                "趨勢預測":
                    "啟用"
                    if scene["prediction_enabled"]
                    else "停用",
            }

            for name, value in fields.items():

                embed.add_field(
                    name=name,
                    value=value,
                    inline=True,
                )

            # AI 設定理由
            embed.add_field(
                name="AI 設定理由",
                value=result.get("reason") or "未提供理由",
                inline=False,
            )

            # 顯示知識庫來源
            sources = result.get("sources", [])

            if sources:

                embed.add_field(
                    name="知識庫參考來源",
                    value="\n".join(sources)[:1024],
                    inline=False,
                )

            embed.set_footer(
                text="AI 建議參數 | 尚未套用 | 非安全標準"
            )

            # 顯示確認及取消按鈕
            await interaction.followup.send(
                embed=embed,
                view=SceneConfirm(
                    interaction.user.id,
                    scene,
                ),
            )

            print("[SCENE] 場景生成成功")

        except (
            requests.RequestException,
            ValueError,
            KeyError,
            TypeError,
        ) as e:

            print(
                f"[SCENE] {type(e).__name__}: {e}"
            )

            await interaction.followup.send(
                "場景生成或參數驗證失敗，"
                "請確認終端機錯誤訊息。"
            )


if __name__ == "__main__":
    bot.run(TOKEN)
