import os
import asyncio
import discord
import requests

from discord import app_commands
from dotenv import load_dotenv
from pathlib import Path

from src.ask_llm import (
    ask_air_quality,
    control_advice,
    is_control_question,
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
    name="ask",
    description="詢問 AI 目前的空氣品質及改善建議",
    guild=GUILD,
)
@app_commands.describe(
    question="你想詢問的問題"
)
async def ask(
    interaction: discord.Interaction,
    question: str,
):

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

            data = await asyncio.to_thread(
                get_status
            )

            if (
                data["latest"] is None
                or not data["fresh"]
            ):

                await interaction.followup.send(
                    "目前沒有有效的即時感測資料。"
                )

                return

            # 取得 Python 規則判定
            advice = control_advice(data)

            # 判斷是否為設備控制問題
            rule_based = is_control_question(question)

            if rule_based:

                answer = advice

                source = "規則判定"

            else:

                answer = await asyncio.to_thread(
                    ask_air_quality,
                    question,
                    data,
                )

                source = "Ollama"

            latest = data["latest"]
            config = data["config"]

            embed = discord.Embed(
                title="AI 空氣品質助手",
                description=(
                    answer[:3500]
                    or "未取得回覆。"
                ),
                color=discord.Color.blue(),
            )

            embed.add_field(
                name="問題",
                value=question,
                inline=False,
            )

            embed.add_field(
                name="參考 CO₂ 濃度",
                value=f"{latest['co2']:.0f} ppm",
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
                name="風扇狀態",
                value=(
                    "運轉中"
                    if latest["fan_on"]
                    else "停止"
                ),
            )

            # LLM 回覆另外顯示確定性的控制判定
            if not rule_based:

                embed.add_field(
                    name="系統控制判定",
                    value=advice,
                    inline=False,
                )

            mode = (
                "模擬資料"
                if data.get("demo")
                else "實際感測"
            )

            embed.set_footer(
                text=(
                    f"{mode} | {source} | "
                    f"{latest['timestamp']}"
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
        ) as e:

            print(f"[ASK] 執行失敗：{e}")

            await interaction.followup.send(
                "分析失敗，請確認 Web API 與 Ollama 是否正常運作。"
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
            name=f"預估達到 {data['config']['co2_high']} ppm",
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
