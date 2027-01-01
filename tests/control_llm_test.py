from src.control_llm import parse_control


while True:

    command = input("\n請輸入控制指令：").strip()

    if command == "q":
        break

    try:
        result = parse_control(command)

        print("解析成功：")
        print(result)

    except Exception as e:
        print(f"解析失敗：{e}")
