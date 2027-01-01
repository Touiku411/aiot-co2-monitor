import os
import asyncio
import discord
import requests
from src.control_llm import parse_control

from discord import app_commands
from dotenv import load_dotenv
from pathlib import Path

from src.ask_llm import (
    answer_environment,
    TEMP_MIN,
    TEMP_MAX,
    HUMIDITY_MIN,
    HUMIDITY_MAX,
)

from src.trend import analyze_trend
from src.chart import generate_chart
from src.ventilation import STATUS_LABELS

chart_lock = asyncio.Lock()
ask_lock = asyncio.Lock()

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

TOKEN = os.environ["DISCORD_BOT_TOKEN"]
GUILD_ID = int(os.environ["DISCORD_GUILD_ID"])

API_URL = "http://127.0.0.1:8765/api/status"
GUILD = discord.Object(id=GUILD_ID)

CONTROL_API_URL = "http://127.0.0.1:8765/api/control"

CONTROL_API_TOKEN = os.getenv("CONTROL_API_TOKEN", "")

CONTROL_USER_ID = os.getenv(
    "DISCORD_CONTROL_USER_ID", ""
)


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

class ControlConfirmView(discord.ui.View):

    def __init__(self, origin, operation):
        super().__init__(timeout=60)

        self.origin = origin
        self.operation = operation
        self.finished = False

    async def interaction_check(self, interaction):

        if (
            interaction.guild_id != GUILD_ID
            or str(interaction.user.id) != CONTROL_USER_ID
            or interaction.user.id != self.origin.user.id
        ):
            await interaction.response.send_message(
                "你沒有設備控制權限。",
                ephemeral=True,
            )
            return False

        return True

    @discord.ui.button(
        label="確認執行",
        style=discord.ButtonStyle.success,
    )
    async def confirm(self, interaction, button):

        if self.finished:
            await interaction.response.send_message(
                "此操作已處理。",
                ephemeral=True,
            )
            return

        self.finished = True
        self.stop()

        await interaction.response.edit_message(
            content="正在提交控制指令……",
            embed=None,
            view=None,
        )

        try:
            response = await asyncio.to_thread(
                requests.post,
                CONTROL_API_URL,
                headers={
                    "Authorization": f"Bearer {CONTROL_API_TOKEN}",
                },
                json=self.operation,
                timeout=5,
            )

            result = response.json()

            if response.status_code == 201:
                job = result["schedule"]
                mode = "模擬預約" if result.get("demo") else "實體預約"
                message = (
                    f"✅ {mode} #{job['id']} 已建立。\n"
                    f"執行時間：{job['run_at'].replace('T', ' ')}\n"
                    "請使用 /schedule_list 查詢或 /schedule_cancel 取消。"
                )
            elif response.status_code == 202:
                message = (
                    "✅ 控制指令已排入佇列。\n"
                    "請使用 /devices 確認執行結果。"
                )
            else:
                message = result.get(
                    "error", "控制請求失敗"
                )

        except (requests.RequestException, ValueError, AttributeError, KeyError, TypeError):
            message = "無法確認控制服務回應；請先查詢狀態或預約，勿重複提交。"

        await self.origin.edit_original_response(
            content=message,
            view=None,
        )

    @discord.ui.button(
        label="取消",
        style=discord.ButtonStyle.secondary,
    )
    async def cancel(self, interaction, button):

        if self.finished:
            await interaction.response.send_message(
                "此操作已處理。",
                ephemeral=True,
            )
            return

        self.finished = True
        self.stop()

        await interaction.response.edit_message(
            content="已取消操作，未控制設備。",
            embed=None,
            view=None,
        )

    async def on_timeout(self):

        if self.finished:
            return

        self.finished = True

        try:
            await self.origin.edit_original_response(
                content="確認逾時，未執行任何操作。",
                embed=None,
                view=None,
            )
        except discord.HTTPException:
            pass


def get_status():
    response = requests.get(API_URL, timeout=3)
    response.raise_for_status()
    return response.json()


def format_value(value, digits=0):
    if value is None:
        return "無資料"

    return f"{value:.{digits}f}"

@bot.tree.command(
    name="ai_control",
    description="使用自然語言控制居家設備",
    guild=GUILD,
)
@app_commands.describe(
    command="例如：10分鐘後開風扇5分鐘，或明天08:30恢復自動換氣"
)
async def ai_control(
    interaction: discord.Interaction,
    command: str,
):

    if (
        interaction.guild_id != GUILD_ID
        or str(interaction.user.id) != CONTROL_USER_ID
    ):
        await interaction.response.send_message(
            "你沒有設備控制權限。",
            ephemeral=True,
        )
        return

    if not command.strip() or len(command) > 200:
        await interaction.response.send_message(
            "請輸入1至200字的控制需求。",
            ephemeral=True,
        )
        return

    await interaction.response.defer(
        thinking=True,
        ephemeral=True,
    )

    if ask_lock.locked():

        await interaction.followup.send(
            "AI 正在處理其他問題，請稍後再試。",
            ephemeral=True,
        )
        return

    try:
        async with ask_lock:

            from src.schedule_parser import parse_timed_control

            operation = await asyncio.to_thread(
                parse_timed_control,
                command,
            )

        action_names = {
            "on": "開啟",
            "off": "關閉",
            "auto": "恢復自動控制",
        }

        embed = discord.Embed(
            title="AI 設備預約控制" if operation.get("run_at") else "AI 居家設備控制",
            description="請確認 AI 解析的控制指令。",
            color=discord.Color.blue(),
        )

        embed.add_field(
            name="使用者指令",
            value=command,
            inline=False,
        )

        embed.add_field(
            name="設備",
            value="排風扇",
        )

        embed.add_field(
            name="操作",
            value=action_names[operation["action"]],
        )

        if operation.get("run_at"):
            embed.add_field(
                name="預約執行時間（台灣時間）",
                value=operation["run_at"].replace("T", " "),
                inline=False,
            )

        if operation["action"] != "auto":
            embed.add_field(
                name="手動控制時間",
                value=f"{operation['minutes']} 分鐘",
            )

        embed.set_footer(
            text="尚未執行 | Ollama 解析 | 60秒內確認"
        )

        view = ControlConfirmView(
            interaction,
            operation,
        )

        await interaction.edit_original_response(
            embed=embed,
            view=view,
        )

    except ValueError as e:

        await interaction.followup.send(
            f"無法解析控制需求：{e}",
            ephemeral=True,
        )

    except (requests.RequestException, KeyError, TypeError):

        await interaction.followup.send(
            "AI 解析失敗，請確認 Ollama 是否運作。",
            ephemeral=True,
        )


@bot.tree.command(
    name="control",
    description="遠端控制居家設備",
    guild=GUILD,
)
@app_commands.choices(
    device=[
        app_commands.Choice(name="排風扇", value="fan"),
    ],
    action=[
        app_commands.Choice(name="開啟", value="on"),
        app_commands.Choice(name="關閉", value="off"),
        app_commands.Choice(name="自動", value="auto"),
    ],
)
async def control(
    interaction: discord.Interaction,
    device: str,
    action: str,
    minutes: app_commands.Range[int, 1, 30] = 5,
):

    if (
        interaction.guild_id != GUILD_ID
        or str(interaction.user.id) != CONTROL_USER_ID
    ):
        await interaction.response.send_message(
            "你沒有設備控制權限。",
            ephemeral=True,
        )
        return

    await interaction.response.defer(
        thinking=True,
        ephemeral=True,
    )

    try:
        response = await asyncio.to_thread(
            requests.post,
            CONTROL_API_URL,
            headers={
                "Authorization": f"Bearer {CONTROL_API_TOKEN}",
            },
            json={
                "device": device,
                "action": action,
                "minutes": minutes,
            },
            timeout=5,
        )

        result = response.json()

        if response.status_code == 202:
            message = (
                "✅ 操作已排入佇列。\n"
                "請透過 /devices 確認執行結果。"
            )
        else:
            message = result.get("error", "控制請求失敗")

        await interaction.followup.send(
            message,
            ephemeral=True,
        )

    except (requests.RequestException, ValueError):
        await interaction.followup.send(
            "無法連線至控制服務。",
            ephemeral=True,
        )



SCHEDULE_API_URL = "http://127.0.0.1:8765/api/schedules"

SCHEDULE_ACTION_LABELS = {"on": "開啟", "off": "關閉", "auto": "恢復自動控制"}
SCHEDULE_STATE_LABELS = {
    "pending": "等待執行",
    "submitted": "已送交控制服務（非實際運轉回授）",
    "expired": "逾時未執行",
    "cancelled": "已取消",
    "failed": "送出失敗",
    "unknown": "中斷時結果未知，未重送",
    "dispatching": "送交中",
}


async def _schedule_permission(interaction):
    if (
        interaction.guild_id != GUILD_ID
        or str(interaction.user.id) != CONTROL_USER_ID
    ):
        await interaction.response.send_message(
            "你沒有設備控制權限。", ephemeral=True
        )
        return False
    return True


def _schedule_headers():
    return {"Authorization": f"Bearer {CONTROL_API_TOKEN}"}


@bot.tree.command(
    name="schedule_list",
    description="查詢待執行的預約與最近紀錄",
    guild=GUILD,
)
async def schedule_list(interaction: discord.Interaction):
    if not await _schedule_permission(interaction):
        return
    await interaction.response.defer(thinking=True, ephemeral=True)
    try:
        response = await asyncio.to_thread(
            requests.get, SCHEDULE_API_URL,
            headers=_schedule_headers(), timeout=5,
        )
        result = response.json()
        if not response.ok:
            await interaction.followup.send(
                result.get("error", "無法查詢預約"), ephemeral=True
            )
            return

        def describe(job):
            duration = f" · {job['minutes']}分鐘" if job["action"] != "auto" else ""
            return (
                f"#{job['id']}｜{job['run_at'].replace('T', ' ')}｜"
                f"{SCHEDULE_ACTION_LABELS[job['action']]}{duration}｜"
                f"{SCHEDULE_STATE_LABELS.get(job['status'], job['status'])}"
            )

        pending = result["pending"]
        recent = result["recent"]
        lines = ["**待執行預約（台灣時間）**"]
        lines.extend(describe(job) for job in pending)
        if not pending:
            lines.append("目前沒有待執行預約")
        lines.append("\n**最近紀錄**")
        lines.extend(describe(job) for job in recent[:5])
        if not recent:
            lines.append("尚無紀錄")
        embed = discord.Embed(
            title="模擬預約管理" if result.get("demo") else "居家設備預約管理",
            description="\n".join(lines),
            color=discord.Color.teal(),
        )
        embed.set_footer(text="已送交不代表設備已運轉；請使用 /devices 確認")
        await interaction.followup.send(embed=embed, ephemeral=True)
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        await interaction.followup.send("無法取得預約資料。", ephemeral=True)


@bot.tree.command(
    name="schedule_cancel",
    description="取消尚未執行的預約",
    guild=GUILD,
)
@app_commands.describe(schedule_id="從 /schedule_list 取得的預約 ID")
async def schedule_cancel(interaction: discord.Interaction, schedule_id: int):
    if not await _schedule_permission(interaction):
        return
    await interaction.response.defer(thinking=True, ephemeral=True)
    try:
        response = await asyncio.to_thread(
            requests.post, SCHEDULE_API_URL + "/cancel",
            headers=_schedule_headers(), json={"id": schedule_id}, timeout=5,
        )
        result = response.json()
        message = (
            f"預約 #{schedule_id} 已取消。"
            if response.ok else result.get("error", "取消失敗")
        )
        await interaction.followup.send(message, ephemeral=True)
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        await interaction.followup.send(
            "無法確認取消結果，請查詢 /schedule_list。", ephemeral=True
        )


@bot.event
async def on_ready():
    print(f"[BOT] 已登入：{bot.user}")


@bot.tree.command(
    name="status",
    description="查詢目前環境與風扇狀態",
    guild=GUILD,
)
async def status(interaction: discord.Interaction):

    await interaction.response.defer(thinking=True)

    try:
        result = await asyncio.to_thread(get_status)

    except (requests.RequestException, ValueError):

        await interaction.followup.send(
            "無法取得感測資料，請確認主程式已啟動。"
        )
        return

    data = result["latest"]
    config = result["config"]

    if data is None:

        await interaction.followup.send(
            "目前正在等待感測資料。"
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
        color=(
            discord.Color.teal()
            if result["fresh"]
            else discord.Color.orange()
        ),
    )

    # 感測資料
    embed.add_field(
        name="CO₂ 濃度",
        value=f"{format_value(data['co2'])} ppm",
    )

    embed.add_field(
        name="溫度",
        value=f"{format_value(data['temperature'], 1)} °C",
    )

    embed.add_field(
        name="濕度",
        value=f"{format_value(data['humidity'], 1)} %",
    )

    embed.add_field(
        name="風扇狀態",
        value=fan_status,
    )

    # 自適應控制設定
    baseline = config.get("baseline_co2")

    embed.add_field(
        name="控制模式",
        value=(
            "自適應控制"
            if config.get("adaptive_enabled")
            else "固定門檻"
        ),
    )

    embed.add_field(
        name="環境基準",
        value=(
            f"{baseline} ppm"
            if baseline is not None
            else "未校正"
        ),
    )

    embed.add_field(
        name="啟動門檻",
        value=f"{config['co2_high']} ppm",
    )

    embed.add_field(
        name="停止門檻",
        value=f"{config['co2_low']} ppm",
    )

    embed.add_field(
        name="控制延遲",
        value=f"{config['control_delay']} 秒",
    )

    if config.get("baseline_warning"):
        embed.add_field(
            name="提醒",
            value="背景 CO₂ 濃度偏高",
            inline=False,
        )

    embed.add_field(
        name="感測時間",
        value=data["timestamp"],
        inline=False,
    )

    embed.set_footer(
        text="Raspberry Pi 5 | SCD40 | AIoT Monitor"
    )

    await interaction.followup.send(embed=embed)

@bot.tree.command(
    name="devices",
    description="查詢居家設備連接與控制狀態（唯讀）",
    guild=GUILD,
)
async def devices(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)

    try:
        result = await asyncio.to_thread(get_status)
        rows = result.get("devices")
        if not rows:
            await interaction.followup.send("尚無設備資料，請確認新版主程式或 Demo 已啟動。")
            return

        embed = discord.Embed(
            title="居家設備狀態",
            description="模擬資料模式" if result.get("demo") else "實體設備模式",
            color=discord.Color.teal(),
        )
        for device in rows:
            if not device["available"]:
                status = "⚪ 尚未連接（預留擴充）"
            else:
                prefix = "模擬" if device["source"] == "simulated" else "已連接"
                command = "開啟" if device["is_on"] is True else "關閉" if device["is_on"] is False else "狀態未知"
                status = f"{prefix} · {command}"
            embed.add_field(name=device["name"], value=status, inline=True)
            
        control_state = result.get("control") or {}

        embed.add_field(
            name="控制模式",
            value=control_state.get("mode", "未知"),
        )

        embed.add_field(
            name="最近操作結果",
            value=control_state.get("last_result") or "尚無操作",
            inline=False,
        )

        embed.set_footer(text="唯讀查詢 | 開關表示控制狀態，非實際運轉回授")
        await interaction.followup.send(embed=embed)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        await interaction.followup.send("無法取得設備資料，請確認新版 Web API 已啟動。")


@bot.tree.command(
    name="ask",
    description="詢問 CO₂、溫度、濕度及居家設備建議",
    guild=GUILD,
)
@app_commands.describe(
    question="例如：目前需要除濕嗎？回家前如何調整環境？"
)
async def ask(
    interaction: discord.Interaction,
    question: str,
):

    if not question.strip() or len(question) > 300:

        await interaction.response.send_message(
            "請將問題限制在1至300字以內。",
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

            data = await asyncio.to_thread(
                get_status
            )

            if (
                data.get("latest") is None
                or not data.get("fresh")
            ):

                await interaction.followup.send(
                    "目前沒有有效的即時感測資料。"
                )

                return

            result = await asyncio.to_thread(
                answer_environment,
                question,
                data,
            )

            info = result["summary"]

            embed = discord.Embed(
                title="AI 智慧居家環境助手",
                description=result["answer"][:3500],
                color=discord.Color.blue(),
            )

            embed.add_field(
                name="問題",
                value=question,
                inline=False,
            )

            embed.add_field(
                name="CO₂ 濃度",
                value=f"{info['co2']:.0f} ppm",
            )

            embed.add_field(
                name="溫度",
                value=f"{info['temperature']:.1f} °C",
            )

            embed.add_field(
                name="相對濕度",
                value=f"{info['humidity']:.1f} %",
            )

            embed.add_field(
                name="風扇控制狀態",
                value=info["fan_text"],
            )

            embed.add_field(
                name="控制模式",
                value=info["mode_text"],
            )

            embed.add_field(
                name="排風門檻",
                value=(
                    f"啟動 {info['high']:.0f} ppm\n"
                    f"停止 {info['low']:.0f} ppm"
                ),
                inline=False,
            )

            embed.add_field(
                name="舒適參考範圍（可調整）",
                value=(
                    f"溫度：{TEMP_MIN:g}–{TEMP_MAX:g} °C\n"
                    f"濕度：{HUMIDITY_MIN:g}–"
                    f"{HUMIDITY_MAX:g}% RH"
                ),
                inline=False,
            )

            embed.add_field(
                name="設備連接與控制狀態",
                value=info["advice"]["devices"],
                inline=False,
            )

            mode = (
                "模擬資料"
                if data.get("demo")
                else "實際感測"
            )

            embed.set_footer(
                text=(
                    f"{mode} | "
                    f"{result['source']} | "
                    f"{data['latest']['timestamp']}\n"
                    "原型舒適參考｜唯讀建議｜未操作設備\n"
                    "開關為控制狀態，非實際運轉回授"
                )
            )

            await interaction.followup.send(
                embed=embed
            )

        except (
            requests.RequestException,
            ValueError,
            KeyError,
            TypeError,
            OverflowError,
            AttributeError,
        ) as exc:

            print(
                f"[ASK] 執行失敗："
                f"{type(exc).__name__}"
            )

            await interaction.followup.send(
                "分析失敗，請確認 Web API 與感測資料是否正常。"
            )

@bot.tree.command(
    name="trend",
    description="查詢最近三分鐘實測 CO2 變化趨勢",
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
            name="風扇狀態",
            value="運轉中" if result["fan_on"] else "停止",
        )

        embed.add_field(
            name="分析樣本",
            value=f"{result['sample_count']} 筆",
        )

        mode = "模擬資料" if data.get("demo") else "實際感測"

        embed.set_footer(
            text=f"{mode} | 歷史實測趨勢 | 最近3分鐘"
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

@bot.tree.command(
    name="ventilation",
    description="查詢風扇啟動前後的 CO₂ 變化及換氣成效",
    guild=GUILD,
)
async def ventilation(interaction: discord.Interaction):
    await interaction.response.defer(thinking=True)
    try:
        data = await asyncio.to_thread(get_status)
        if not data.get("fresh"):
            await interaction.followup.send("目前沒有有效的即時感測資料。")
            return
        a = data.get("ventilation")
        if a is None:
            await interaction.followup.send("尚無換氣紀錄，請等待風扇啟動。")
            return
        label = STATUS_LABELS.get(a["status"], a["status"])
        color = discord.Color.orange() if a["status"] in ("rising", "flat") else discord.Color.green() if a["status"] in ("improving", "target_reached") else discord.Color.blue()
        embed = discord.Embed(title="智慧換氣成效偵測", description=label, color=color)
        def slope(key):
            value = a[key]
            return f"{value:+.1f} ppm/min" if value is not None else "資料不足"
        embed.add_field(name="紀錄", value="本輪換氣" if a["active"] else "上次換氣（已停止）")
        embed.add_field(name="觀察時間", value=f"{a['duration_seconds']:.0f} 秒")
        embed.add_field(name="啟動前速率", value=slope("before_slope"))
        embed.add_field(name="啟動後速率", value=slope("after_slope"))
        embed.add_field(name="CO₂ 變化", value=f"{a['start_co2']:.0f} → {a['current_co2']:.0f} ppm（{a['change_ppm']:+.0f} ppm）", inline=False)
        eta = a["minutes_to_low"] if a["active"] else None
        eta_text = "暫無估計" if eta is None else "已達門檻" if eta == 0 else f"{eta:.1f} 分鐘"
        embed.add_field(name=f"預估達 {a['low_threshold']} ppm", value=eta_text)
        embed.add_field(name="換氣後有效樣本", value=f"{a['sample_count']} 筆 / {a['span_seconds']:.0f} 秒")
        if a["alerted"]:
            embed.add_field(name="提醒", value="本輪曾偵測到 CO₂ 持續未明顯下降；不代表已確認風扇故障。", inline=False)
        if a["interrupted"]:
            embed.add_field(name="資料中斷", value="觀察時間及變化量從資料恢復後重新計算。", inline=False)
        mode = "模擬資料" if data.get("demo") else "實際感測"
        embed.set_footer(text=f"{mode} | 趨勢估計，非保證；不修改控制規則")
        await interaction.followup.send(embed=embed)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        await interaction.followup.send("無法取得換氣成效，請確認新版 Web API 已啟動。")


if __name__ == "__main__":
    bot.run(TOKEN)
