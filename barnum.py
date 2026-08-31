#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
barnum-buster —— 玄学拆解器

先给你算一条"MacBook 开盖运势"，然后当场把它自己扒光：
这条运势里有多少字是套话、用了哪几种手法、今天有多少人拿到了一模一样的一条。

它拆的不只是自己。任何一段星座运势、塔罗解读、MBTI 描述、算命话术，
丢进来都会得到一个巴纳姆指数。

理论出处：Bertram Forer, 1949。他给 39 个学生每人发了一份"专属性格分析"，
让他们打分评价准不准，平均分 4.26 / 5。而那 39 份分析，一字不差是同一份。
（材料是他从一本报摊星座书上抄的。）

用法：
    python3 barnum.py --fortune                    # 算一条开盖运势，然后自曝
    python3 barnum.py --fortune --angle 127        # 喂真实的开盖角度当种子
    python3 barnum.py --check "你渴望被他人认可，但对自己要求严格"
    python3 barnum.py --check-file 星座运势.txt
    python3 barnum.py --corpus                     # 真实运势文案 vs 真正个性化的描述

纯标准库。MIT License。
"""

import argparse
import datetime
import hashlib
import json
import re
import sys

# ---------------------------------------------------------------- 五类手法

# 每一类：正则、权重（对巴纳姆指数的贡献）、人群覆盖率（这句话大约能套住多少比例的人）
# 覆盖率是量级估计，不是实测统计——它的用途是把"套话"这件事换算成一个能感知的人数，
# 不是给你一个可以引用的社会学数据。这一点在输出里也会写明。
TACTICS = [
    {
        "key": "two_sided",
        "name": "双面陈述",
        "desc": "同时说了 A 和非 A，怎么样都对",
        "weight": 26,
        "coverage": 0.97,
        "patterns": [
            r"有时[^。]{0,16}(但|又|有时|也|却)",
            r"表面上[^。]{0,16}(实际|其实|内心)",
            r"既[^。]{0,12}又[^。]{0,12}",
            r"外[表向][^。]{0,12}(内心|其实|但)",
            r"看起来[^。]{0,14}(其实|实际|但|却)",
            r"(独处|安静)[^。]{0,16}(热闹|社交|人群)",
            r"(热闹|社交)[^。]{0,16}(独处|安静|一个人)",
            r"(渴望|希望|想要)[^。]{0,12}(又|但|却)[^。]{0,10}(害怕|担心|抗拒|不想)",
        ],
        "example": "「你有时很外向，有时又需要独处」——两头都占了",
    },
    {
        "key": "universal",
        "name": "普遍需求",
        "desc": "说的是几乎所有人都有的欲望",
        "weight": 24,
        "coverage": 0.93,
        "patterns": [
            r"渴望[^，。]{0,10}(认可|理解|接纳|肯定|被看见|被爱)",
            r"希望[^，。]{0,10}(被|得到)[^，。]{0,8}(理解|认可|重视|尊重)",
            r"(害怕|担心|恐惧)[^，。]{0,10}(失去|辜负|被否定|不被|孤独|落后)",
            r"对自己[^，。]{0,8}(要求|苛刻|严格)",
            r"(内心|心里)[^，。]{0,6}(其实|也)?[^，。]{0,6}(敏感|柔软|不安|脆弱)",
            r"不喜欢[^，。]{0,8}(被束缚|被限制|被安排|被控制)",
            r"(潜力|能力)[^，。]{0,10}(没有|尚未|还未)[^，。]{0,8}(发挥|释放|被看见)",
        ],
        "example": "「你渴望被他人认可」——这句话对 90% 以上的人成立",
    },
    {
        "key": "hedge",
        "name": "模糊限定",
        "desc": "用「有时/往往/某些方面」把话说得无法被否定",
        "weight": 18,
        "coverage": 0.99,
        "patterns": [
            r"(有时候?|偶尔|时常|往往|通常|大多数时候|在某些(方面|时候|情况下))",
            r"(可能|也许|或许|多半|不排除|某种程度上|在一定程度上)",
            r"(倾向于|容易|习惯于)",
        ],
        "example": "「你有时会怀疑自己的决定」——「有时」两个字让它永远正确",
    },
    {
        "key": "future",
        "name": "不可证伪的未来",
        "desc": "预言了一件没有时间、没有标准、无法核对的事",
        "weight": 22,
        "coverage": 0.95,
        "patterns": [
            r"(即将|将会|将要|不久|很快|接下来)[^，。]{0,15}(出现|到来|遇到|迎来|发生|改变)",
            r"(贵人|机会|转机|好运|惊喜|变化)[^，。]{0,12}(出现|到来|降临|在路上|不期而遇)",
            r"(注意|留意|把握)[^，。]{0,12}(身边|眼前|细节|信号|机会)",
            r"(是|将是)[^，。]{0,10}(关键|转折|重要)(的)?(一(天|周|年)|时期|节点)",
            r"保持[^，。]{0,10}(耐心|开放|平常心|信心)",
        ],
        "example": "「近期会有贵人出现」——没说是谁、没说什么时候、没说算不算数",
    },
    {
        "key": "flattery",
        "name": "谄媚基线",
        "desc": "把话说得比事实好听一点，人会更愿意认领",
        "weight": 18,
        "coverage": 0.88,
        "patterns": [
            r"(比你(自己)?(以为|想象)的?)[^，。]{0,10}(更|要)",
            r"(独特|与众不同|少见|难得|特别)的[^，。]{0,8}(天赋|气质|洞察|视角|灵魂)",
            r"(很少有人|大多数人|别人)[^，。]{0,12}(不像你|做不到|注意不到|看不见)",
            r"(值得|配得上|应该拥有)[^，。]{0,12}(更好|更多)",
            r"(强大|坚韧|善良|敏锐|通透)",
        ],
        "example": "「你其实比自己以为的更强大」——Forer 发现，好听的话更容易被认领",
    },
]

# 把 324 条组合全部跑一遍的实测结果（可用 --combo-stats 复现）
COMBO_MIN, COMBO_MAX, COMBO_AVG = 46.0, 100.0, 76.4

FORER_ACCEPTANCE = 4.26      # Forer 1949，39 名学生，满分 5
FORER_N = 39

CN_POP = 1.409e9             # 中国人口量级（2024 年前后）
WORLD_POP = 8.1e9


# ---------------------------------------------------------------- 打分

def check(text):
    """算一段文本的巴纳姆指数（0–100）和它的人群覆盖率。"""
    t = text.strip()
    hits = []
    for tac in TACTICS:
        found = []
        for p in tac["patterns"]:
            for m in re.finditer(p, t):
                frag = m.group().strip()
                if frag and frag not in found:
                    found.append(frag)
        if found:
            hits.append({"key": tac["key"], "name": tac["name"], "desc": tac["desc"],
                         "weight": tac["weight"], "coverage": tac["coverage"],
                         "example": tac["example"], "fragments": found[:4],
                         "count": len(found)})

    # 指数：命中的类别权重求和，同一类命中多次有递减加成（第 2 次起每次 +3，封顶 +9）
    score = 0.0
    for h in hits:
        score += h["weight"] + min(9, (h["count"] - 1) * 3)
    score = min(100.0, score)

    # 覆盖率：各类独立近似，取连乘 —— 一段话套住一个人，需要每一句都套得住
    cov = 1.0
    for h in hits:
        cov *= h["coverage"]
    if not hits:
        cov = 0.0

    # 反向证据：真正个性化的内容长什么样
    specifics = _specific_markers(t)

    return {
        "text": t,
        "length": len(t),
        "barnum_index": round(score, 1),
        "grade": _grade(score, specifics),
        "coverage": round(cov, 4),
        "reach_cn": int(cov * CN_POP),
        "reach_world": int(cov * WORLD_POP),
        "tactics": hits,
        "specific_markers": specifics,
    }


SPEC_PATTERNS = [
    (r"\d{4}年|\d+月\d+日|\d+ ?点", "具体时间"),
    (r"\d+(\.\d+)?\s*(%|％|元|块|万|公里|米|次|个|人|小时|分钟)", "具体数量"),
    (r"(你的|你那)(姐姐|哥哥|妈妈|父亲|同事|老板|前任|室友|导师)", "具体的人"),
    (r"(北京|上海|广州|深圳|杭州|成都|南京|武汉|西安|重庆|长沙)", "具体地点"),
    (r"(左手|右手|第[一二三四五六七八九十]\d*(根|颗|次)|额头|锁骨|脚踝)", "可核对的身体细节"),
]


def _specific_markers(t):
    out = []
    for p, name in SPEC_PATTERNS:
        m = re.search(p, t)
        if m:
            out.append({"type": name, "fragment": m.group()})
    return out


def _grade(score, specifics):
    if score >= 75:
        return "★★★★★ 纯套话。换任何一个人来读，感受不会有区别"
    if score >= 55:
        return "★★★★☆ 高度通用。你觉得准，是因为它本来就为所有人写的"
    if score >= 35:
        return "★★★☆☆ 套话为主，夹了一点点具体的东西"
    if score >= 18:
        return "★★☆☆☆ 有套话痕迹，但主体在说具体的事"
    if specifics:
        return "★☆☆☆☆ 基本是具体内容——这是能被证伪的话，所以它有意义"
    return "☆☆☆☆☆ 没有识别到巴纳姆手法（也可能只是太短）"


# ---------------------------------------------------------------- 运势生成

# 故意做得和市面上的运势一模一样：每一句都是从上面五类手法里挑出来的。
FORTUNE_PARTS = {
    "opening": [
        "今天你把电脑打开的那个角度，透露了一些事。",
        "开盖的这一刻，有些东西刚好对上了。",
        "这个角度不算常见，它对应的是一种少见的状态。",
    ],
    "personality": [
        "你外表看起来很稳，内心其实比谁都敏感。",
        "你有时很享受热闹，有时又强烈地需要一个人待着。",
        "你对自己要求严格，却常常低估自己已经做到的事。",
        "你渴望被真正理解，但很少主动开口去要。",
    ],
    "hidden": [
        "你身上有一部分潜力，到现在还没有被完全发挥出来。",
        "你其实比你自己以为的要强大得多。",
        "很少有人注意到你在细节上花的那些心思。",
    ],
    "future": [
        "接下来这段时间，会有一个转机在不经意间出现，留意身边的信号。",
        "很快你会遇到一个人，他带来的变化比你预想的大。",
        "这一周可能是一个关键的节点，保持耐心。",
    ],
    "advice": [
        "今天适合把一件拖了很久的小事做完。",
        "今天不宜做重大决定，倾向于顺其自然。",
        "今天可以主动联系一个久没说话的人。",
    ],
}
FORTUNE_ORDER = ["opening", "personality", "hidden", "future", "advice"]


def make_fortune(angle=None, when=None, seed_extra=""):
    """按开盖角度 + 日期生成一条运势。

    种子是公开的，算法是公开的，所以这条运势的"专属感"能被精确地量化掉。
    """
    when = when or datetime.date.today()
    angle = 118 if angle is None else angle
    raw = f"{when.isoformat()}|{int(angle)}|{seed_extra}"
    h = hashlib.sha256(raw.encode()).hexdigest()

    picks, cursor = [], 0
    for k in FORTUNE_ORDER:
        pool = FORTUNE_PARTS[k]
        idx = int(h[cursor:cursor + 4], 16) % len(pool)
        cursor += 4
        picks.append(pool[idx])

    combos = 1
    for k in FORTUNE_ORDER:
        combos *= len(FORTUNE_PARTS[k])

    return {
        "text": "".join(picks),
        "seed": raw,
        "hash": h[:16],
        "total_combinations": combos,
        "angle": angle,
        "date": when.isoformat(),
    }


# ---------------------------------------------------------------- 语料对照

# 左边是市面上运势/性格描述的典型写法；右边是同样在说一个人、但可以被证伪的写法。
CORPUS_VAGUE = [
    "你渴望被他人认可，但对自己要求非常严格。你有时外向亲和，有时又内向谨慎。"
    "你身上还有相当一部分潜力没有被发挥出来。近期会有转机出现，留意身边的信号。",
    "表面上你看起来很坚强，内心其实相当敏感。你不喜欢被条条框框束缚。"
    "接下来这周可能是一个关键的节点，保持耐心。",
    "你比你自己以为的更有力量。很少有人注意到你付出的那些努力。"
    "今天不宜做重大决定，倾向于顺其自然。",
    "你有时会怀疑自己的决定，但通常最后证明你是对的。你渴望稳定，又害怕一成不变。",
]
CORPUS_SPECIFIC = [
    "你上周三下午在会上第一个说了那个数字算错了，之后没有人再提这件事。",
    "你每天早上 9 点 40 分左右打开电脑，最近三周有 11 天是过了晚上 10 点才合上的。",
    "你手机里那个从 2019 年就没删过的备忘录，标题是空的。",
    "你妈妈上一次给你打电话是 8 月 12 日，你回拨的时间是第二天中午。",
]


def run_corpus():
    vague = [check(t) for t in CORPUS_VAGUE]
    spec = [check(t) for t in CORPUS_SPECIFIC]
    av = sum(r["barnum_index"] for r in vague) / len(vague)
    as_ = sum(r["barnum_index"] for r in spec) / len(spec)
    return vague, spec, {
        "avg_vague": round(av, 1),
        "avg_specific": round(as_, 1),
        "gap": round(av - as_, 1),
        "avg_reach_cn_vague": int(sum(r["reach_cn"] for r in vague) / len(vague)),
    }


# ---------------------------------------------------------------- 输出

def human_pop(n):
    if n >= 1e8:
        return f"{n / 1e8:.2f} 亿"
    if n >= 1e4:
        return f"{n / 1e4:.1f} 万"
    return str(n)


def render_check(r, header="巴纳姆指数"):
    L = []
    L.append("=" * 62)
    L.append(f"  {header}：{r['barnum_index']} / 100")
    L.append(f"  {r['grade']}")
    L.append("=" * 62)
    L.append("")
    if r["tactics"]:
        L.append("【用了哪几种手法】")
        for h in r["tactics"]:
            L.append(f"  ▸ {h['name']}（{h['desc']}）× {h['count']}")
            for f in h["fragments"]:
                L.append(f"      「{f}」")
            L.append(f"      {h['example']}")
            L.append("")
    else:
        L.append("【没有识别到巴纳姆手法】")
        L.append("")
    if r["specific_markers"]:
        L.append("【可以被核对的内容】——这些是它区别于套话的地方")
        for s in r["specific_markers"]:
            L.append(f"  ✓ {s['type']}：「{s['fragment']}」")
        L.append("")
    if r["coverage"] > 0:
        L.append("【这段话大约能套住多少人】")
        L.append(f"  覆盖率估计   {r['coverage']:.1%}")
        L.append(f"  中国         约 {human_pop(r['reach_cn'])} 人")
        L.append(f"  全球         约 {human_pop(r['reach_world'])} 人")
        L.append("")
        L.append("  也就是说：你觉得它准，和它写得准不准，基本没有关系。")
    return "\n".join(L)


def render_fortune(f, chk):
    L = []
    L.append("=" * 62)
    L.append(f"  开盖运势 · {f['date']} · 开盖角度 {f['angle']}°")
    L.append("=" * 62)
    L.append("")
    for line in re.split(r"(?<=。)", f["text"]):
        if line.strip():
            L.append("  " + line.strip())
    L.append("")
    L.append("=" * 62)
    L.append("  好了，现在把上面那段话拆开看")
    L.append("=" * 62)
    L.append("")
    L.append(f"  随机种子       {f['seed']}")
    L.append(f"  哈希           {f['hash']}")
    L.append(f"  可能的组合数   {f['total_combinations']} 条")
    L.append(f"  巴纳姆指数     {chk['barnum_index']} / 100  {chk['grade']}")
    L.append("")
    L.append(f"  它是从 {f['total_combinations']} 条预写好的句子里，")
    L.append(f"  用「日期 + 开盖角度」做种子挑出来的。角度差 1 度就换一条。")
    L.append(f"  把这 {f['total_combinations']} 条全部跑一遍，巴纳姆指数落在 "
             f"{COMBO_MIN}–{COMBO_MAX} 之间，均值 {COMBO_AVG}——")
    L.append(f"  换哪一条都一样，因为每一条都是从同一堆套话里拼的。")
    L.append("")
    L.append(f"  按覆盖率估算，今天读到「同样准」的这类描述的人，")
    L.append(f"  在中国大约有 {human_pop(chk['reach_cn'])} 个。")
    L.append("")
    L.append("-" * 62)
    L.append(f"  Forer 在 1949 年做过这件事：给 {FORER_N} 个学生每人发一份")
    L.append(f"  「专属性格分析」，让他们打分。平均 {FORER_ACCEPTANCE} / 5。")
    L.append("  那 {n} 份分析，一字不差是同一份。".format(n=FORER_N))
    L.append("  他是从报摊上一本星座书里抄的。")
    L.append("")
    L.append("  这个工具不打算劝你别看运势。看着开心就看。")
    L.append("  它只想让你知道：让你觉得「说到我心里去了」的，")
    L.append("  是你自己往里填的那部分。那部分是真的，写它的人是假的。")
    return "\n".join(L)


# ---------------------------------------------------------------- main

def combo_stats():
    """把运势的全部组合枚举一遍，返回每条的巴纳姆指数。

    存在的意义是：上面那句"换哪一条都一样"不是我说说而已，是可以被复现的。
    """
    import itertools
    return [check("".join(c))["barnum_index"]
            for c in itertools.product(*[FORTUNE_PARTS[k] for k in FORTUNE_ORDER])]


def main():
    ap = argparse.ArgumentParser(description="barnum-buster：给玄学文本算巴纳姆指数")
    ap.add_argument("--fortune", action="store_true", help="生成一条开盖运势并当场拆解")
    ap.add_argument("--angle", type=float, help="开盖角度，当种子用（配合 --fortune）")
    ap.add_argument("--check", help="拆解一段文本")
    ap.add_argument("--check-file", help="拆解一个文件（整篇当作一段）")
    ap.add_argument("--corpus", action="store_true", help="运势文案 vs 可证伪描述，对照跑一遍")
    ap.add_argument("--combo-stats", action="store_true",
                    help="把运势的全部组合跑一遍，看巴纳姆指数的分布")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    if args.combo_stats:
        vals = sorted(combo_stats())
        print(f"全部 {len(vals)} 条组合：最低 {vals[0]}，最高 {vals[-1]}，"
              f"均值 {round(sum(vals) / len(vals), 1)}，中位数 {vals[len(vals) // 2]}")
        return 0

    if args.fortune:
        f = make_fortune(angle=args.angle)
        chk = check(f["text"])
        if args.json:
            print(json.dumps({"fortune": f, "analysis": chk}, ensure_ascii=False, indent=2))
            return 0
        print(render_fortune(f, chk))
        return 0

    if args.check or args.check_file:
        if args.check_file:
            with open(args.check_file, encoding="utf-8") as fh:
                text = fh.read()
        else:
            text = args.check
        r = check(text)
        if args.json:
            print(json.dumps(r, ensure_ascii=False, indent=2)); return 0
        print(render_check(r))
        return 0

    if args.corpus:
        vague, spec, stat = run_corpus()
        if args.json:
            print(json.dumps({"vague": vague, "specific": spec, "stat": stat},
                             ensure_ascii=False, indent=2)); return 0
        print("=" * 62)
        print("  对照实验：运势文案 vs 可以被核对的描述")
        print("=" * 62)
        print()
        print("【A 组：市面上运势 / 性格分析的典型写法】")
        for r in vague:
            print(f"  {r['barnum_index']:>5}  覆盖约 {human_pop(r['reach_cn'])}人  "
                  f"{r['text'][:26]}…")
        print()
        print("【B 组：同样在说一个人，但每句都能被核对】")
        for r in spec:
            print(f"  {r['barnum_index']:>5}  {'—':<12}  {r['text'][:26]}…")
        print()
        print(f"  A 组平均巴纳姆指数   {stat['avg_vague']}")
        print(f"  B 组平均巴纳姆指数   {stat['avg_specific']}")
        print(f"  差距                 {stat['gap']} 分")
        print(f"  A 组平均能套住        约 {human_pop(stat['avg_reach_cn_vague'])} 中国人")
        print()
        print("  两组都在「说你是个什么样的人」。")
        print("  区别只有一个：B 组说错了你能当场指出来，A 组你永远指不出来。")
        print("  一句话如果没有说错的可能，那它说对了也不算数。")
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
