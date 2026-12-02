"""
Expense categories and a simple keyword guess.

The guess only saves a tap; the user can change it with the buttons
under each record. Unknown items stay uncategorised ("").
"""

CATEGORIES = ["餐飲", "交通", "住宿", "購物", "娛樂", "其他"]

ICONS = {
    "餐飲": "🍜",
    "交通": "🚃",
    "住宿": "🏨",
    "購物": "🛍️",
    "娛樂": "🎡",
    "其他": "📦",
}

# Checked in this order; the first category with a matching word wins.
KEYWORDS = {
    "交通": [
        "計程車", "的士", "taxi", "uber", "grab", "地鐵", "捷運", "電車",
        "火車", "新幹線", "巴士", "公車", "bus", "train", "metro", "subway",
        "jr", "機票", "flight", "airline", "高鐵", "加油", "停車", "parking",
        "suica", "icoca", "pasmo", "t-money", "交通", "船", "ferry", "租車",
    ],
    "住宿": [
        "飯店", "酒店", "旅館", "民宿", "旅店", "住宿", "hotel", "hostel",
        "airbnb", "inn", "ryokan",
    ],
    "餐飲": [
        "拉麵", "麵", "飯", "餐", "早餐", "午餐", "晚餐", "宵夜", "咖啡", "茶",
        "飲料", "便當", "壽司", "燒肉", "烤肉", "火鍋", "甜點", "蛋糕", "麵包",
        "啤酒", "酒", "零食", "冰", "小吃", "雞", "牛", "豬", "魚", "海鮮",
        "snack", "coffee", "latte", "tea", "lunch", "dinner", "breakfast",
        "ramen", "sushi", "meal", "food", "cafe", "starbucks", "mcdonald",
        "burger", "pizza", "beer", "drink", "bakery",
    ],
    "娛樂": [
        "門票", "樂園", "迪士尼", "博物館", "美術館", "溫泉", "電影", "ktv",
        "演唱會", "ticket", "disney", "usj", "museum", "onsen", "movie",
        "tour", "spa", "massage", "按摩",
    ],
    "購物": [
        "衣", "鞋", "包", "外套", "褲", "藥妝", "藥", "化妝", "保養", "伴手禮",
        "紀念品", "手錶", "耳機", "購物", "免稅", "uniqlo", "gu", "donki",
        "唐吉", "muji", "無印", "nike", "adidas", "apple", "airpods",
        "iphone", "shopping", "souvenir", "gift", "shirt", "shoes", "bag",
        "軟膏", "藥膏", "貼布", "眼藥", "維他命", "面膜", "乳液", "化妝水",
        "防曬", "洗面", "牙膏", "曼秀雷敦", "合利他命", "休足時間", "樂敦",
        "大國", "松本清", "撒隆巴斯",
    ],
}


def guess_category(item):
    text = str(item or "").lower()

    for category, words in KEYWORDS.items():
        for word in words:
            if word.isascii():
                # Whole-word match for English ("gu" must not match "guide").
                padded = f" {text} "
                for sep in ",.;:/()-_":
                    padded = padded.replace(sep, " ")

                if f" {word} " in padded:
                    return category
            elif word in text:
                return category

    return ""


def label(category):
    if category in ICONS:
        return f"{ICONS[category]}{category}"

    return "未分類"
