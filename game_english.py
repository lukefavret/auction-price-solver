"""Map recognized English game text to the auction solver's existing vocabulary."""
import re

CATEGORIES = {
    'industrial supplies': '工业物资',
    'clothing & daily goods': '日用服饰',
    'tactical equipment': '战术装备',
    'jewelry & accessories': '珠宝饰品',
    'collectibles & commemorative': '收藏纪念',
    'audio-visual files': '音像文件',
}
CATEGORY_ALIASES = {
    **CATEGORIES,
    'jawelry & accessories': '珠宝饰品', 'jewalry & accessories': '珠宝饰品',
    'clothing & everyday': '日用服饰', 'clothing & dally goods': '日用服饰',
    'clothing & daily use': '日用服饰', 'tactics equipment': '战术装备',
    'collectibles & commemoratives': '收藏纪念',
    'industrial materials': '工业物资',
}
AGENTS = {
    'Hoshimi Miyabi': '雅', 'Miyabi': '雅', 'Vivian': '薇薇安', 'Ellen': '艾莲', 'Nicole': '妮可',
    'Ye Shunguang': '叶瞬光', 'Nangong Yu': '南宫羽',
}
LABELS = {
    'Auction Tycoon': '拍卖大亨', 'New Money Room': '新贵场', 'Tycoon Room': '富豪场',
    'Select Agent': '角色选择', 'Agent Selection': '角色选择', 'Confirm': '确定',
    'Next': '下一步', 'Log': '记录', 'History': '记录', 'Records': '记录',
    'Free': '免费', 'Buy': '购买', 'Purchase': '购买', 'Bid': '竞价', 'Bld': '竞价',
    'Limit reached': '上限', 'Sold': '已成交', 'Won': '已拍得', 'Bid Limit': '上限',
    'Minimum Bid': '最低出价', 'Confirm Bid': '确认出价',
    'Final Auction': '最终拍卖', 'Settlement': '结算', 'Results': '结算',
    'Purchase Clue': '线索购买', 'Buy Clues': '线索购买', 'Clue Shop': '线索购买', 'Clue Purchase': '线索购买',
    'Public Clue': '公共线索', 'Public Clues': '公共线索', 'Clue Board': '公共线索', 'Publlc Clues': '公共线索',
    'Clue Auction': '线索拍卖', 'Clue Auctlon': '线索拍卖',
    'Surprise Box Value': '盲盒价值', 'Blind Box Value': '盲盒价值', 'Total Item Value': '盲盒价值',
    'Winning Bidder Spend': '获拍者花费', 'Winner’s Expense': '获拍者花费', 'Winner’s Spending': '获拍者花费', 'Winning Bid': '获拍者花费',
    'Winning Bidder Earnings': '获拍者收益', 'Winner’s Profit': '获拍者收益', 'Winner’s Earnings': '获拍者收益',
    'Reference Valuation': '参考估值', 'Reference Value': '参考估值', 'Estimated Value': '参考估值', 'Reference Estimate': '参考估值',
    'Invested This Round': '本局投入', 'Clue Investment': '本局投入', 'Clue Spending': '本局投入', 'Total Spent': '本局投入',
    'Total Investment': '本局投入', 'Bidding Phase': '出价阶段', 'Bidding Stage': '出价阶段',
    'Collectible Details': '藏品详情', 'Item Details': '藏品详情',
    'Possible Items': '藏品详情', 'Possible Collectibles': '藏品详情',
    'Final Auction Starting Soon': '即将进入终拍环节',
    'Entering the Final Auction': '即将进入终拍环节',
    'Category Reveal': '品类揭示', 'Outline Reveal': '轮廓透视',
    'Bids Exhausted': '次数耗尽',
    **AGENTS, **CATEGORY_ALIASES,
}

NUMBER = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?|\?'
AVERAGE_NUMBER = r'(?:\d{1,3}(?:,\d{3})+|\d+)(?:(?:\.\d{1,6})?\s*[km]|(?:\.\d{1,2})?)|\?'
CATEGORY = '|'.join(map(re.escape, CATEGORY_ALIASES))
CATEGORY_KEYS = {re.sub(r'[^a-z0-9]', '', name.replace('&', 'and')): key
                 for name, key in CATEGORY_ALIASES.items()}

CATEGORY_SCOPE = rf'(?:{CATEGORY})(?:(?:, | and )(?:{CATEGORY}))*'
SELECTIONS = {'highest-grade': '最高品质', 'highest-quality': '最高品质',
              'highest-value': '最高价值', 'largest': '占格最多'}
ITEM = r'(?:items?|collectibles?)'
SCOPE = (rf'(?:all |every )?(?:(?:grade |rank )?[cbasz](?:-rank|-grade| rank| grade)? )?{ITEM}'
         rf'(?: that take up exactly \d+ (?:tiles?|cells?)| in (?:the )?{CATEGORY_SCOPE} categor(?:y|ies))?'
         rf'|(?:all )?{CATEGORY_SCOPE}(?: {ITEM})?'
         rf'|(?:all )?(?:occupying )?\d+[- ](?:cells?|tiles?) {ITEM}')
METRICS = {
    'total value': '总价值', 'total price': '总价值',
    'total count': '总数量', 'total number': '总数量', 'count': '总数量',
    'number': '总数量', 'average value per cell': '每格的均价',
    'average value per occupied cell': '每格的均价', 'average value per occupied tile': '每格的均价',
    'average value per tile': '每格的均价', 'average price per occupied cell': '每格的均价',
    'average price per cell': '每格的均价', 'average cell value': '每格的均价',
    'average item value': '平均单件价值', 'average value per item': '平均单件价值',
    'average value': '平均单件价值', 'average price': '平均单件价值',
    'total occupied cells': '总占格数', 'total cells occupied': '总占格数',
    'total cells': '总占格数',
}
FIELDS = {'silhouette': '轮廓', 'categories': '品类', 'outline': '轮廓', 'shape': '轮廓', 'quality': '品质', 'rarity': '品质',
          'category': '品类', 'full information': '完整信息', 'full details': '完整信息'}


def words(text):
    return re.sub(r'[^a-z0-9]', '', text.lower())


LABEL_KEYS = {words(key): value for key, value in LABELS.items()}


def scope_text(subject):
    categories = tuple(dict.fromkeys(canonical for category, canonical in CATEGORY_ALIASES.items() if category in subject))
    if categories:
        return '、'.join(categories) + '类藏品'
    rank = re.search(r'\b([cbasz])(?:-rank|-grade| rank| grade)? (?:items?|collectibles?)$', subject)
    if rank:
        return '所有' + rank[1].upper() + '级藏品'
    size = re.search(r'(\d+)[- ](?:cells?|tiles?)', subject)
    if size:
        return '占格数恰好为' + size[1] + '格的藏品'
    return '所有藏品'


def canonical_text(text):
    if not re.search(r'[a-zA-Z]', text) or re.search(r'[\u3400-\u9fff]', text):
        return text
    text = ' '.join(text.strip().split())
    english = text.lower().replace('’', "'").replace('，', ',').replace('．', '.').rstrip('.!')
    english = re.sub(r'(?<=\d),\s+(?=\d{3}(?:\D|$))', ',', english)
    english=re.sub(r'(?<![a-z0-9])\$-rank\b','s-rank',english)
    english=re.sub(r'(?<![\d,])7\?(?= (?:tiles?|items?)(?:$|[.!]))','?',english)
    english=re.sub(r'\b(?:sithouette|siihovetta|silhouetta)\b','silhouette',english)
    english=re.sub(r'\bfull (?:detalls|detalis|detalles)\b','full details',english)

    if re.fullmatch(r'[b3]idl[i1l]{1,2}mitreached,?nomorebids(?:allowed)?',
                    re.sub(r'\s+', '', english)):
        return '次数耗尽'

    # Small text can lose spaces between words in OCR. These patterns still
    # require the full clue, including its count and any grade qualifier.
    compact = re.sub(r'[\s‐‑–—-]', '', english)
    rank_outline = re.fullmatch(r'revealthes(?:i|l)lhouettes?ofall([cbasz])rankitems',compact)
    if rank_outline:
        return f'显示所有{rank_outline[1].upper()}级藏品的轮廓'
    category_outline=re.fullmatch(r'revealthes(?:i|l)lhouettes?of(?:all)?(.+?)(?:items)?',compact)
    if category_outline:
        for label,category in CATEGORY_ALIASES.items():
            if words(label)==words(category_outline[1]):
                return f'显示{category}类藏品的轮廓'
    # Keep the metric prefix explicit. Compact only this anchored category
    # sentence so wrapped and joined OCR lines can use the same category map.
    category_average = re.fullmatch(
        rf'(?:the)?average(?:item)?(?:value|price)(per(?:item|(?:occupied)?(?:cell|tile)))?'
        rf'(?:of|in|for)(.+?)is({AVERAGE_NUMBER})', re.sub(r'\s+', '', english))
    if category_average:
        name = category_average[2].removeprefix('the')
        name = re.sub(r'(?:items?|collectibles?|category)$', '', name)
        category = CATEGORY_KEYS.get(words(name.replace('&', 'and')))
        if category:
            unit = category_average[1] or ''
            kind = '每格的均价' if unit.endswith(('cell', 'tile')) else '平均单件价值'
            return f'{category}类藏品的{kind}为{category_average[3].upper()}'
    largest_item_value = re.fullmatch(
        rf'1randomitemthattakesupthemosttileshasavalueof({NUMBER})', compact)
    if largest_item_value:
        return f'随机1件占格最多藏品的价值为{largest_item_value[1]}'
    compact=compact.replace('fulldetalis','fulldetails')
    footprint = re.fullmatch(r'1randomtopqualityitemtakesup(\d{1,3}|\?)tiles?', compact)
    if footprint:
        return '随机1件最高品质藏品的占格数为' + footprint[1] + '格'
    random_reveal = re.fullmatch(r'randomlyrevealthe(silhouettes?|fulldetails|quality|category)of([1-6])(topquality)?items?', compact)
    if random_reveal:
        fields={'silhouette':'轮廓','silhouettes':'轮廓','fulldetails':'完整信息','quality':'品质','category':'品类'}
        scope='最高品质' if random_reveal[3] else ''
        return f'随机显示{random_reveal[2]}件{scope}藏品的{fields[random_reveal[1]]}'

    english = english.replace('highest grade item', 'highest-grade item').replace('highest quality item', 'highest-quality item')
    english = english.replace('highest value item', 'highest-value item')
    english = english.replace('highest grade collectible', 'highest-grade collectible').replace('highest quality collectible', 'highest-quality collectible')
    english = english.replace('highest value collectible', 'highest-value collectible')
    label = LABEL_KEYS.get(words(english))
    if label:
        return label
    prefix = re.match(r'(public|personal|auction|bid) clues?(?:[({]+s[)}])?\s*:\s*', english)
    if prefix:
        kind = {'public': '公共', 'personal': '个人', 'auction': '竞拍', 'bid': '竞拍'}[prefix[1]]
        return kind + '线索:' + canonical_text(text[prefix.end():].strip(' |'))
    round_number = re.fullmatch(r'(?:round|turn)\s*([1-4])', english)
    if round_number:
        return '第' + round_number[1] + '回合'
    english=re.sub(r'(highest quality of all items this collection is )s?\$$',r'\1s',english)
    english=english.replace('of all items this collection', 'of the items')
    english=english.replace('top-quality item', 'highest-grade item') if 'randomly reveal' in english else english
    auction_quality=re.fullmatch(r'the highest item quality in this auction is ([cbasz?7])',english)
    if auction_quality:
        grade=auction_quality[1]
        return '本场藏品的最高品质为'+('?' if grade=='7' else grade.upper())
    english=english.replace('fulldetalis','fulldetails').replace('full detalis','full details')
    selection_reveal=re.fullmatch(r'randomly select ([12]) categor(?:y|ies),? then reveal the (?:quality|quotity) of all items in the(?: selected(?: categor(?:y|ies))?)?',english.strip())
    if selection_reveal:
        return f'随机选择{selection_reveal[1]}种品类，显示所选品类全部藏品的品质'
    if re.fullmatch(r'randomly selects? 1 category and reveals? the full details of all items in that category',english):
        return '随机选择1种品类，显示该品类的所有藏品的完整信息'
    size_average=re.fullmatch(rf'the average value of all items that take up exactly (\d+) tiles? (?:is|ia) ({NUMBER})',english)
    if size_average:
        return f'占格数恰好为{size_average[1]}格的藏品的平均单件价值为{size_average[2]}'
    english=re.sub(r'^revealed tha full details\b','revealed the full details',english)
    english=re.sub(r'^randomly reveals\b','randomly reveal',english)
    english=re.sub(r'of (\d+) items? that tak(?:e|es|as) up the most tiles$',r'of \1 largest item',english)
    highest = re.fullmatch(r'(?:the )?highest (?:quality|rarity|grade)(?: (?:of|among) (?:the )?(?:items|collectibles))?\s*(?:is|:)\s*(?:grade |rank )?([cbasz?])(?:-rank|-grade)?', english)
    if highest:
        return '本场藏品的最高品质为' + highest[1].upper()
    ranked_tiles = re.fullmatch(rf'all ([cbasz])[- ]rank items take up a total of ({NUMBER}) tiles?',english)
    if ranked_tiles:
        return f'所有{ranked_tiles[1].upper()}级藏品的总占格数为{ranked_tiles[2]}格'
    top_value = re.fullmatch(rf'1 random top-quality item has a value of ({NUMBER})', english)
    if top_value:
        return '随机1件最高品质藏品的价值为' + top_value[1]
    largest_value = re.fullmatch(rf'1 randomly selected item among those occupying the most tiles has a value of ({NUMBER})', english)
    if largest_value:
        return '随机1件占格最多藏品的价值为' + largest_value[1]
    english=re.sub(r'of (\d+) items? of the highest-value$',r'of \1 highest-value item',english)
    selection = '|'.join(SELECTIONS)
    witness = re.fullmatch(rf'(?:the )?(value|cell count|number of cells) of (?:a |one |1 )random ({selection}) (?:item|collectible)\s*(?:is|:)\s*({NUMBER})(?: cells?)?', english)
    if witness and SELECTIONS[witness[2]] != '最高价值':
        return '随机1件' + SELECTIONS[witness[2]] + '藏品的' + ('价值' if witness[1] == 'value' else '占格数') + '为' + witness[3]
    exact_size = re.fullmatch(rf'among items that occupy exactly (\d+) tiles?, the average value per item is ({NUMBER})', english)
    if exact_size:
        return f'占格数恰好为{exact_size[1]}格的藏品的平均单件价值为{exact_size[2]}'
    grade_average = re.fullmatch(rf'among ([cbasz])-rank items, the average value per item is ({NUMBER})', english)
    if grade_average:
        return f'所有{grade_average[1].upper()}级藏品的平均单件价值为{grade_average[2]}'
    metric = '|'.join(METRICS)
    stat = re.fullmatch(rf'(?:the )?({metric}) (?:of|for|in) ({SCOPE})\s*(?:is|:)\s*({AVERAGE_NUMBER})(?: (?:items?|cells?))?', english)
    if stat:
        subject = scope_text(stat[2])
        if '、' not in subject:
            return subject + '的' + METRICS[stat[1]] + '为' + stat[3]
    stat = re.fullmatch(rf'({SCOPE})\s*[:–-]\s*({metric})\s*(?:is|:)\s*({AVERAGE_NUMBER})(?: (?:items?|cells?))?', english)
    if stat:
        subject = scope_text(stat[1])
        if '、' not in subject:
            return subject + '的' + METRICS[stat[2]] + '为' + stat[3]
    for pattern, canonical in (
        (r'(?:clues )?purchased(?: this round)?\s*:?\s*(\d+\s*/\s*\d+)', '本轮已购'),
        (r'(?:my [o0]ffer|my bid|bid preview)\s*:?\s*(\d{1,3}(?:[,.]\d{3})+|\d+)', '我的出价'),
        (r'(?:bids remaining|remaining bids)\s*:?\s*([0-5])', '次数'),
    ):
        match = re.fullmatch(pattern, english)
        if match:
            return canonical + match[1].replace(' ', '')
    random_scope = rf'(?:(?:a |one )?random|\d+ random) (?:(?:grade |rank )?[cbasz](?:-rank|-grade)? |(?:{selection}) )?{ITEM}'
    reveal = re.fullmatch(rf'(randomly reveal|reveal|reveals|revealed|show|shows|showed) (?:the )?(.+?) (?:of|for) ({SCOPE}|{random_scope}|\d+ (?:(?:{selection}) )?{ITEM})', english)
    if reveal:
        fields = re.split(r'\s*(?:,\s*(?:and\s+)?| and )\s*', reveal[2])
        fields = [field.removesuffix('s') if field.removesuffix('s') in FIELDS else field for field in fields]
        if all(field in FIELDS for field in fields):
            subject = scope_text(reveal[3])
            prefix = '已揭示' if reveal[1] in ('revealed', 'showed') else '显示'
            if reveal[1] == 'randomly reveal' or 'random' in reveal[3]:
                count = re.match(r'\d+', reveal[3])
                prefix = '随机显示' + (count[0] if count else '1') + '件'
                selected = next((value for key, value in SELECTIONS.items() if key + ' ' in reveal[3]), '')
                subject = selected + subject.removeprefix('所有')
            if prefix == '已揭示' and '类藏品' in subject:
                subject = subject.replace('类藏品','品类下全部藏品')
            attrs = [FIELDS[field] for field in fields]
            if prefix == '显示' and '轮廓' in attrs and '品质' in attrs and len(attrs) == 2:
                attrs = ['轮廓', '品质']
            if prefix.startswith('随机显示'):
                attrs = [field for field in ('轮廓', '品质', '品类', '完整信息') if field in attrs]
                if attrs == ['轮廓', '品质']:
                    attrs.reverse()
                suffix = '、'.join(attrs[:-1]) + '和' + attrs[-1] if len(attrs) > 1 else attrs[0]
            else:
                suffix = '与'.join(attrs)
            return prefix + subject + '的' + suffix
    return text.replace(' ', '')
