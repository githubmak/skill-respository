#!/usr/bin/env python3
"""Check storyboard structure, timing, basic composition, and language conflicts."""
import argparse
import json
import math
import re
import sys
from pathlib import Path

UNIT = re.compile(
    r"^###\s+(生成单元|镜头)\s+([^｜|\n]+?)\s*[｜|]\s*时长[：:]\s*"
    r"(\d+(?:\.\d+)?)\s*(?:秒|[sS])([^\n]*)",
    re.M,
)
WINDOW = re.compile(r"^\s*(?:-\s*)?(\d+(?:\.\d+)?)\s*秒?\s*[—–-]\s*(\d+(?:\.\d+)?)\s*秒\s*[｜|]\s*(.+)$", re.M)
SIZES = re.compile(r"大特写|特写|近中景|中近景|近景|中全景|大全景|全景|中景|远景|半身")
MOVEMENTS = re.compile(r"固定|静止|推|拉|移|跟拍|跟随|环绕|短弧|升降|升机|降机|后退|前移|摇|俯仰|甩|穿越|变焦|手持|轨道|航拍|锁定|急停")
CONTRADICTIONS = re.compile(
    r"固定(?:机位|镜头)(?:缓慢|快速|持续|同时)?"
    r"(?:横移|侧移|推进|推近|拉远|后退|环绕|升降|跟拍)"
)
LEGACY_FIELDS = ["起幅与连续性", "摄影与构图", "光影、环境色彩与材质", "画面与表演时间线", "台词与声音层次", "落幅状态"]
FIELDS = LEGACY_FIELDS[:3] + ["特效、粒子与介质"] + LEGACY_FIELDS[3:]
GLOBAL_COMMON = ["项目直投参数", "本集共用视觉规则"]
GLOBAL_OLD_COMMON = ["项目直投参数", "全局摄影规则"]
SCENE_CURRENT = ["场景摄影规则", "场景光色与影调基线", "场景资产图提示词", "道具资产图提示词", "场景空间位置关系", "Seedance 独立直投生成单元"]
LIGHT_VALUE = re.compile(r"\d+(?:\.\d+)?\s*(?:[—–~～至到-]\s*\d+(?:\.\d+)?)?\s*[Kk](?![A-Za-z0-9_])|\d+\s*开尔文|纯色(?:灯|光)|单色(?:灯|光)|无有效(?:光源|照明)")
GLOBAL_LEGACY_LIGHT = ["全局影调", "全局光影", "全局环境色彩"]
GLOBAL_CURRENT_LIGHT = ["全局光色与影调基线"]
GLOBAL_END = ["本集正向提示词", "本集负面提示词"]

def validate(raw, mode="refined", max_unit_seconds=30.0, require_focal_length=True, schema="auto", music="on", unit_music=None):
    errors = []
    unit_music = unit_music or {}
    if music not in ("auto", "on", "off") or any(v not in ("on", "off") for v in unit_music.values()):
        return ["配乐设置须为auto/on/off，单元覆盖须为on/off"]
    if not math.isfinite(max_unit_seconds) or max_unit_seconds <= 0 or max_unit_seconds > 30:
        return ["生成单元时长上限必须为有限正数"]
    raw = raw.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    comments = re.findall(r"<!--.*?-->", raw, re.S)
    body = re.sub(r"<!--.*?-->", "", raw, flags=re.S).lstrip()
    if comments:
        errors.append("精修正文仍包含HTML交接注释")
    is_project = bool(
        re.match(r"# 《.+》[^\n]*Seedance 独立直投版", body)
        or re.search(r"^## 项目直投参数\s*$", body, re.M)
    )
    current = schema != "legacy"
    required_fields = FIELDS if current else LEGACY_FIELDS
    if is_project and schema != "generic":
        if not re.match(r"# 《.+》[^\n]*Seedance 独立直投版", body):
            errors.append("正式标题不符合Seedance独立直投版格式")
        positions = []
        headings = set(re.findall(r"^## (.+?)\s*$", body, re.M))
        common = GLOBAL_COMMON if current else GLOBAL_OLD_COMMON
        light = [] if current else (GLOBAL_CURRENT_LIGHT if "全局光色与影调基线" in headings else GLOBAL_LEGACY_LIGHT)
        global_head = body.split("\n# 场景", 1)[0]
        expected = common + (["本集配音、配乐与声音规则"] if "本集配音、配乐与声音规则" in headings else []) + light + GLOBAL_END
        for key in expected:
            found = re.search(r"^## " + re.escape(key) + r"\s*$", global_head, re.M)
            if not found:
                errors.append("缺少全局栏目：" + key)
            else:
                positions.append(found.start())
                tail = global_head[found.end():]
                value = re.split(r"^#{1,2} ", tail, maxsplit=1, flags=re.M)[0].strip()
                if not value:
                    errors.append("全局栏目为空：" + key)
        if positions != sorted(positions):
            errors.append("全局栏目顺序不正确")
        if current and any(key in headings for key in ["全局摄影规则"] + GLOBAL_CURRENT_LIGHT + GLOBAL_LEGACY_LIGHT):
            errors.append("当前格式须将具体摄影与光色移入各场，不保留旧全局摄影/光色栏目")
    if schema != "generic" and (is_project or re.search(r"^# 场景", body, re.M)):
        scenes = list(re.finditer(r"^# 场景[^\n]+", body, re.M))
        if not scenes:
            errors.append("缺少场景标题")
        for i, scene in enumerate(scenes):
            section = body[scene.end():scenes[i+1].start() if i+1 < len(scenes) else len(body)]
            scene_positions = []
            for key in (SCENE_CURRENT if current else ["场景资产图提示词", "道具资产图提示词", "场景空间位置关系"]):
                found = re.search(r"^## " + re.escape(key) + r"[^\n]*$", section, re.M)
                if not found:
                    errors.append(scene.group(0) + "：缺少场景栏目 " + key)
                    continue
                scene_positions.append(found.start())
                value = re.split(r"^#{1,2} ", section[found.end():], maxsplit=1, flags=re.M)[0].strip()
                if not value:
                    errors.append(scene.group(0) + "：场景栏目为空 " + key)
                if current and key == "场景光色与影调基线" and not LIGHT_VALUE.search(value):
                    errors.append(scene.group(0) + "：光色基线缺少主光色温设计或纯色光/无有效照明例外")
            if scene_positions != sorted(scene_positions):
                errors.append(scene.group(0) + "：场景栏目顺序不正确")

    if re.search(r"^## (?:场景级导演设计源|场级导演设计源|来源原文)", body, re.M):
        errors.append("来源/导演设计源泄漏到正式正文")
    if re.search(r"脸部只写|按本技能|只在此栏|不得被省略|使用\s+\$", body):
        errors.append("正文包含写作指令，请转换为实际画面")
    matches = list(UNIT.finditer(body))
    if not matches:
        errors.append("未找到“### 生成单元”标题")
        return errors
    ids = set()
    unknown_music = set(unit_music) - {m.group(2).strip() for m in matches}
    if unknown_music:
        errors.append("配乐覆盖引用不存在单元：" + ",".join(sorted(unknown_music)))
    total = 0.0
    shot_focal_tail = {}  # Same shot can span windows or generation units.
    seen_shots, last_shot = set(), None
    any_music_enabled = False
    for i, match in enumerate(matches):
        kind = match.group(1)
        sid = match.group(2).strip()
        duration = float(match.group(3))
        title_tail = match.group(4)
        if kind == "生成单元" and not re.search(r"[｜|]\s*承载[：:]", title_tail):
            errors.append(sid + "：生成单元标题缺少“承载”字段")
        if sid in ids:
            errors.append(sid + "：镜号重复")
        ids.add(sid)
        total += duration
        if duration <= 0 or (kind == "生成单元" and duration > max_unit_seconds):
            errors.append(sid + "：时长必须大于0，生成单元不得超过" + str(max_unit_seconds) + "秒")
        text = body[match.end():matches[i+1].start() if i+1 < len(matches) else len(body)]
        text = re.split(r"^# 场景[^\n]*", text, maxsplit=1, flags=re.M)[0]
        field_matches = list(re.finditer(r"^- ([^\n：:]+)[：:][ \t]*", text, re.M))
        fields = {}
        field_names = []
        for fi, fm in enumerate(field_matches):
            name = fm.group(1).strip()
            canonical = re.sub(r"[（(][^\n）)]*[）)]$", "", name).strip()
            if canonical in FIELDS + ["本生成单元特殊正向约束", "本生成单元特殊负面约束"]:
                name = canonical
            field_names.append(name)
            if name in fields:
                errors.append(sid + "：字段重复 " + name)
            fields[name] = text[fm.end():field_matches[fi+1].start() if fi+1 < len(field_matches) else len(text)].strip()
        if schema not in ("generic", "legacy"):
            actual_fields = [name for name in field_names if name in required_fields]
            if actual_fields != required_fields:
                errors.append(sid + "：核心字段缺失、重复或顺序错误")
        for field in (required_fields if schema != "generic" else ["画面与表演时间线"]):
            if field not in fields:
                errors.append(sid + "：缺少字段 " + field)
            elif not fields[field]:
                errors.append(sid + "：字段为空 " + field)
        if schema not in ("generic", "legacy"):
            lighting = fields.get("光影、环境色彩与材质", "")
            if lighting and not LIGHT_VALUE.search(lighting):
                errors.append(sid + "：光影栏缺少当前主光色温设计或纯色光/无有效照明例外")
        if re.search(r"(?m)^- 配乐/音效协同[：:]", text):
            errors.append(sid + "：配乐/音效协同须写入对应镜头时间窗的声音内容，不单设字段")
        timeline = re.search(r"^- 画面与表演时间线[：:]\s*\n(.*?)(?=^- \S|\Z)", text, re.S | re.M)
        if not timeline:
            errors.append(sid + "：时间线必须使用嵌套条目，不能写成同行概述")
            continue
        content = timeline.group(1)
        windows = list(WINDOW.finditer(content))
        for line in content.splitlines():
            if re.match(r"^\s*(?:-\s*)?[+-]?\d[^\n]*[｜|]", line) and not WINDOW.fullmatch(line):
                errors.append(sid + "：存在无法解析的时间段：" + line.strip())
        if not windows:
            errors.append(sid + "：缺少嵌套时间段")
            continue
        previous = 0.0
        music_windows = 0
        unit_shots = []
        for j, window in enumerate(windows):
            start, end = float(window.group(1)), float(window.group(2))
            window_text = window.group(3)
            if abs(start - previous) > 0.05 or end <= start:
                errors.append(sid + "：时间段不连续或起止无效")
            previous = end
            if not SIZES.search(window_text):
                errors.append(sid + "：时间段须明确景别")
            focal_parts = re.split(r"[｜|]", window_text)
            focal_text = focal_parts[1] if len(focal_parts) > 1 else ""
            focal_text = re.sub(r"(-?\d+(?:\.\d+)?)\s*→\s*(?=-?\d+(?:\.\d+)?\s*(?:mm|毫米))", r"\1mm→", focal_text, flags=re.I)
            focal_values = re.findall(r"(-?\d+(?:\.\d+)?)\s*(?:mm|毫米)", focal_text, re.I)
            if not focal_values or any(float(value) <= 0 for value in focal_values):
                errors.append(sid + "：时间段须填写正数焦段，单位支持mm或毫米")
            segment = content[window.end():windows[j+1].start() if j+1 < len(windows) else len(content)]
            compiled = window_text + "\n" + segment
            shot_key = re.sub(r"^镜头\s*", "", focal_parts[0].strip()) if focal_parts else ""
            if shot_key and shot_key != last_shot:
                if shot_key in seen_shots:
                    errors.append(sid + "：已结束镜号重新出现；切镜后返回原机位也须使用新镜号")
                seen_shots.add(shot_key)
                last_shot = shot_key
            if shot_key and (not unit_shots or unit_shots[-1] != shot_key):
                unit_shots.append(shot_key)
            if shot_key and focal_values and all(float(value) > 0 for value in focal_values):
                focal_numbers = [float(value) for value in focal_values]
                zoom = "变焦" in compiled or "→" in focal_text
                prior = shot_focal_tail.get(shot_key)
                if zoom and len(focal_numbers) < 2:
                    errors.append(sid + "：连续变焦须在变化窗的焦段栏明确起止焦段")
                if len(focal_numbers) > 1:
                    if not zoom:
                        errors.append(sid + "：同一时间窗多个焦段须明确连续变焦")
                if prior is not None and abs(prior - focal_numbers[0]) > 0.01:
                    errors.append(sid + "：同镜起始焦段与前窗/前单元末值不接续")
                shot_focal_tail[shot_key] = focal_numbers[-1]
            if re.search(r"配乐[：:][ \t]*\S", compiled):
                music_windows += 1
            sound = re.search(r"声音[：:][ \t]*([^\n]+)", compiled)
            if not sound or not sound.group(1).strip() or re.match(r"配乐[：:]", sound.group(1).strip()):
                errors.append(sid + "：时间段缺少实际声音/有因静默说明")
            # A camera label alone is not a picture. Inline pictures remain supported.
            picture_body = re.split(r"(?:声音|配乐)[：:]", segment, maxsplit=1)[0].strip()
            inline = re.split(r"(?:声音|配乐)[：:]", "｜".join(focal_parts[2:]), maxsplit=1)[0].strip()
            inline_picture = re.split(r"[，,。；;]", inline, maxsplit=1)
            if not picture_body and (len(inline_picture) < 2 or not inline_picture[1].strip()):
                errors.append(sid + "：时间段缺少实际画面/表演过程")
            if not shot_key:
                errors.append(sid + "：时间段缺少承载镜号")
            # Only inspect camera declarations, not an actor pushing/pulling an object.
            camera_text = inline.split("声音：", 1)[0]
            camera_lines = re.findall(r"(?:摄影机|摄像机|镜头)(?:[^。\n]*)(?:固定|静止|推进|推近|拉远|后退|横移|侧移|跟拍|环绕|摇摄|升降)[^。\n]*", picture_body)
            if not MOVEMENTS.search(camera_text + " ".join(camera_lines)):
                errors.append(sid + "：时间段缺少明确的运镜或固定方式（剪切不等于机位运动）")
            if CONTRADICTIONS.search(compiled):
                errors.append(sid + "：存在“固定机位/镜头”与位移运镜并存的术语矛盾")
        if kind == "生成单元":
            carried = re.search(r"[｜|]\s*承载[：:]\s*([^｜|]*)", title_tail)
            if carried:
                # Parenthetical fragment descriptions are metadata, not shot IDs.
                mapping_text = re.sub(r"（[^）]*）|\([^)]*\)", "", carried.group(1))
                declared_shots = re.findall(r"(?<![\w-])S\d+-\d+(?![\w-])", mapping_text)
                if not declared_shots:
                    # Preserve custom IDs in explicitly retained templates.
                    declared_shots = [re.sub(r"^镜头\s*", "", item.strip()) for item in re.split(r"[、,，/\s]+", mapping_text.strip()) if item.strip() and item.strip() != "镜头"]
                if list(dict.fromkeys(declared_shots)) != list(dict.fromkeys(unit_shots)):
                    errors.append(sid + "：标题承载镜号与时间线镜号或顺序不一致")
        music_mode = unit_music.get(sid, music)
        if music_mode == "auto":
            music_mode = "on" if (is_project and "本集配音、配乐与声音规则" in body) or music_windows else "off"
        any_music_enabled = any_music_enabled or music_mode == "on"
        if music_mode == "on" and music_windows != len(windows):
            errors.append(sid + "：配乐开启时每窗须写实际音乐状态，包括有因停奏")
        if music_mode == "off" and music_windows:
            errors.append(sid + "：配乐关闭范围不得新增配乐行")
        if abs(previous - duration) > 0.05:
            errors.append(sid + "：时间线镜尾与标题时长不一致")
    if is_project and schema != "generic" and current and any_music_enabled and "本集配音、配乐与声音规则" not in headings:
        errors.append("配乐版缺少本集配音、配乐与声音规则")
    declared = re.search(r"(?:实际总时长|成片时长|总时长)[：:]?\s*(?:约\s*)?(\d+(?:\.\d+)?)\s*秒", body)
    if is_project and schema != "generic" and not declared:
        errors.append("项目参数须明确写出已有总时长字段及秒数（如成片总时长或实际总时长）")
    elif declared and abs(float(declared.group(1)) - total) > 0.5:
        errors.append("总时长与镜长之和不一致：镜头合计 " + str(round(total, 2)) + " 秒")
    return errors

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--source", type=Path, help="原文快照；与--ledger一起逐字核对台词")
    parser.add_argument("--ledger", type=Path, help="按原文建立的version=1台词索引，兼容制作阶段索引")
    parser.add_argument("--mode", choices=["refined"], default="refined", help="兼容技能的精修入口")
    parser.add_argument("--max-unit-seconds", type=float, default=30.0, help="当前采用的生成单元上限")
    parser.add_argument("--require-focal-length", action="store_true", default=True, help="旧命令兼容；数值焦段始终强制校验，支持mm或毫米")
    parser.add_argument("--schema", choices=["auto", "current", "legacy", "generic"], default="auto", help="auto/current检查当前场景级格式；legacy仅供明确保留的旧版，generic保留用户锁定自定义栏目")
    parser.add_argument("--music", choices=["auto", "on", "off"], default="on", help="传入已解析的项目开关，未设置默认on；auto仅兼容历史稿推定")
    parser.add_argument("--unit-music", action="append", default=[], metavar="G1=off", help="明确的单元配乐覆盖，可重复；不改变正文格式")
    parser.add_argument("--voice-field", action="append", default=[], help="generic 模板的额外台词栏名，可重复")
    args = parser.parse_args()
    if args.voice_field and args.schema != "generic":
        parser.error("--voice-field 仅适用 generic")
    overrides = {}
    for setting in args.unit_music:
        parts = setting.split("=", 1)
        if len(parts) != 2 or not parts[0].strip() or parts[1] not in ("on", "off"):
            parser.error("--unit-music 使用 G1=on 或 G1=off")
        overrides[parts[0].strip()] = parts[1]
    if not math.isfinite(args.max_unit_seconds) or args.max_unit_seconds <= 0 or args.max_unit_seconds > 30:
        parser.error("--max-unit-seconds 必须大于0且不得超过30")
    if bool(args.source) != bool(args.ledger):
        parser.error("原文台词核对须同时提供--source和--ledger")
    try:
        raw = args.path.read_text(encoding="utf-8")
        errors = validate(raw, args.mode, args.max_unit_seconds, args.require_focal_length, args.schema, args.music, overrides)
        if args.source:
            from dialogue_fidelity import verify_layers
            chunks = []
            normalized = raw.lstrip('\ufeff').replace('\r\n', '\n').replace('\r', '\n')
            units = list(UNIT.finditer(normalized))
            for i, unit in enumerate(units):
                content = normalized[unit.end():units[i+1].start() if i+1 < len(units) else len(normalized)]
                content = re.split(r'^# 场景[^\n]*', content, maxsplit=1, flags=re.M)[0]
                names = {"台词与声音层次"}
                if args.schema == "generic":
                    names.update(["对白记录", *args.voice_field])
                fields = list(re.finditer(r"^- ([^\n：:]+)[：:][ \t]*", content, re.M))
                found = []
                for j, field in enumerate(fields):
                    label = field[1].strip()
                    base = re.sub(r"[（(][^\n）)]*[）)]$", "", label).strip()
                    if label in names or base in names:
                        end = fields[j+1].start() if j+1 < len(fields) else len(content)
                        found.append(content[field.end():end].strip())
                if len(found) != 1:
                    errors.append(unit[2].strip() + "：未唯一定位台词栏，原文未验证。核实模板映射或人工逐句检查。")
                    continue
                chunks.append((unit[2].strip(), found[0]))

            result = verify_layers([('精修台词栏', chunks)], args.source.read_bytes(), json.loads(args.ledger.read_bytes()))
            errors.extend(result['errors'])
            for note in result['notes']:
                print('NOTE: ' + note)
        else:
            print('NOTE: 未提供原文快照与台词索引，仅做结构检查，台词原文核对未执行。')
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))
    from editorial_hints import editorial_hints
    for hint in editorial_hints(raw):
        print('HINT: ' + hint)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("结构与时间校验通过；仍须人工核对实际受光、特效/介质形态与尺度及持续/退出，并逐镜复查焦点、实际后景、来源、人物演绎和连续状态；非空与关键词不证明创作质量。")
    if args.source:
        print('台词已按提供的原文区间核对文字、说话人/类型、顺序及跨镜拼接；原文提取覆盖与归属依据仍须人工确认。')
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
