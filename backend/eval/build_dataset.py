"""Build eval/dataset.json from the hand-written labels below.

Each labelled item names a reference USDA FoodData Central entry (``fdc``)
and a reference weight in grams. The script fetches the reference entry's
per-100 g nutrients from USDA and freezes everything into dataset.json, so
evaluation runs never depend on re-fetching labels.

Labelling rules
---------------
* Reference grams come from the USDA portion table of the reference entry
  (e.g. "1 large egg = 50 g") whenever the user names a countable unit or a
  household measure. Volumes are converted with the entry's own cup weight
  (1 cup = 236.6 ml). Weights the user states explicitly are used as-is.
* Items whose amount is vague ("some broccoli", "a handful", "with milk")
  get a standard USDA serving and are tagged ``vague``; their quantity is not
  scored and they are reported separately.
* A match is counted as correct when the matched USDA description contains
  every ``include`` term (``a|b`` means either) and none of the ``exclude``
  terms. This accepts equivalent entries (e.g. a different egg entry) while
  rejecting a different food (e.g. duck egg, egg white, raw rice for cooked).

Run from backend/:  python -m eval.build_dataset
"""

import json
from pathlib import Path

import requests

from config import USDA_API_KEY

OUT = Path(__file__).parent / "dataset.json"
CUP_ML = 236.6

# key: (fdc_id, include terms, exclude terms)
EGG_EXC = ["duck", "goose", "quail", "turkey", "egg, white", "yolk", "dried", "substitute", "nog"]
MILK_EXC = ["dry", "evaporated", "condensed", "chocolate", "cheese", "yogurt", "human", "goat",
            "soy", "almond", "rice", "coconut", "buttermilk", "babyfood"]
FOODS = {
    "egg": (171287, ["egg"], EGG_EXC),
    "egg_boiled": (173424, ["egg"], EGG_EXC),
    "egg_scrambled": (172187, ["egg"], EGG_EXC + ["frozen mixture"]),
    "egg_fried": (173423, ["egg"], EGG_EXC),
    "apple": (171688, ["apple"], ["juice", "sauce", "dried", "pie", "chips", "dehydrated", "croissant"]),
    "toast_white": (174925, ["bread", "white"], []),
    "toast_any": (174925, ["bread"], ["crumbs", "stuffing", "pudding", "naan", "pita", "banana", "corn"]),
    "bread_ww": (172688, ["bread", "whole"], ["naan", "paratha", "chapati", "crumbs"]),
    "butter": (173410, ["butter"], ["peanut", "almond", "apple", "oil", "cashew", "cookie", "bean", "light"]),
    "peanut_butter": (174266, ["peanut butter"], ["candies", "cookie", "cracker", "sandwich"]),
    "milk": (171265, ["milk"], MILK_EXC),
    "oats": (173904, ["oat"], ["bran", "roll", "cookie", "bar", "flour", "babyfood"]),
    "rice_white": (168878, ["rice", "white", "cooked"], ["flour", "cake", "noodle", "pudding"]),
    "rice_brown": (169704, ["rice", "brown", "cooked"], ["flour", "cake"]),
    "pasta": (169737, ["cooked", "pasta|spaghetti|macaroni|noodle"], ["spinach", "squash", "denny", "meatball"]),
    "chicken_breast": (171477, ["chicken", "breast"], ["fried", "batter", "nugget", "patty", "sandwich"]),
    "chicken_thigh": (172388, ["chicken", "thigh"], ["fried", "batter"]),
    "salmon": (175168, ["salmon"], ["smoked", "canned", "lox", "salad"]),
    "smoked_salmon": (171985, ["salmon", "smoked|lox"], []),
    "ground_beef": (174034, ["beef", "ground"], []),
    "broccoli_cooked": (169967, ["broccoli"], ["raab", "chinese", "leaves", "stalks", "soup", "cheese"]),
    "carrot": (170393, ["carrot"], ["juice", "dehydrated", "cake", "canned"]),
    "potato_baked": (170093, ["potato"], ["sweet", "chip", "fries", "french", "mashed", "dehydrated",
                                          "salad", "baked, skin", "skin only"]),
    "sweet_potato": (168483, ["sweet potato"], ["fries", "french", "canned", "leaves", "chips"]),
    "avocado": (171705, ["avocado"], ["oil", "dressing", "guacamole"]),
    "greek_yogurt": (330137, ["yogurt", "greek"], ["strawberry", "vanilla", "flavor", "blueberry", "honey", "frozen"]),
    "yogurt_plain": (171284, ["yogurt", "plain"], ["greek", "frozen"]),
    "cheddar": (328637, ["cheddar"], ["imitation", "nonfat", "fat free", "low fat", "soup", "cracker"]),
    "cheddar_slice": (170899, ["cheddar"], ["imitation", "nonfat", "fat free", "low fat", "soup", "cracker"]),
    "swiss": (171251, ["swiss"], ["low fat", "process", "food", "chard"]),
    "mozzarella": (170845, ["mozzarella"], ["sticks", "substitute", "pizza"]),
    "parmesan": (171247, ["parmesan"], ["reduced fat", "topping"]),
    "cottage": (173417, ["cottage"], ["fruit", "vegetables"]),
    "cream_cheese": (173418, ["cheese", "cream"], ["fat free", "low fat", "spread", "cottage", "sour", "ice"]),
    "banana": (173944, ["banana"], ["pepper", "dehydrated", "powder", "chips", "bread", "babyfood", "plantain"]),
    "orange": (169097, ["orange"], ["juice", "peel", "roughy", "tomato", "carbonated", "marmalade"]),
    "orange_juice": (169098, ["orange juice|juice, orange"], ["babyfood", "drink", "carbonated"]),
    "strawberries": (167762, ["strawberr"], ["guava", "jam", "frozen", "syrup", "yogurt", "ice cream"]),
    "blueberries": (171711, ["blueberr"], ["muffin", "frozen", "canned", "jam", "yogurt"]),
    "grapes": (174683, ["grape"], ["juice", "leaves", "tomato", "jelly", "jam", "raisin", "grapefruit"]),
    "pear": (169118, ["pear"], ["prickly", "canned", "juice", "nectar", "dried"]),
    "watermelon": (167765, ["watermelon"], ["rind", "seeds", "juice"]),
    "pineapple": (169124, ["pineapple"], ["topping", "juice", "canned", "frozen", "dried"]),
    "mango": (169910, ["mango"], ["dried", "nectar", "juice", "chutney"]),
    "kiwi": (168153, ["kiwi"], ["dried"]),
    "raisins": (168165, ["raisin"], ["bread", "bran", "cookie", "cereal", "chocolate"]),
    "almonds": (170567, ["almond"], ["flour", "oil", "butter", "paste", "nougat", "milk", "candies"]),
    "walnuts": (170187, ["walnut"], ["oil", "glazed", "black", "muffin"]),
    "cashews": (169421, ["cashew"], ["butter", "oil"]),
    "peanuts": (174262, ["peanut"], ["butter", "oil", "flour", "candies", "brittle", "cookie", "bar"]),
    "olive_oil": (171413, ["oil", "olive"], ["anchov", "mayonnaise", "corn"]),
    "canola_oil": (172336, ["oil", "canola|vegetable|rapeseed"], []),
    "honey": (169640, ["honey"], ["cereal", "ham", "sausage", "babyfood", "candies", "roll"]),
    "sugar": (169655, ["sugar"], ["brown", "substitute", "maple", "powdered", "potato", "cookie"]),
    "maple_syrup": (169661, ["syrup", "maple"], ["table blend", "pancake"]),
    "jam": (169641, ["jam|preserves|jelly|jellies"], []),
    "coffee": (171890, ["coffee"], ["instant", "creamer", "liqueur", "substitute"]),
    "tea": (173227, ["tea"], ["iced", "sweetened", "ready-to-drink"]),
    "cola": (174852, ["cola"], ["reduced sugar", "diet", "pina"]),
    "beer": (168746, ["beer"], ["light", "batter", "root"]),
    "wine_red": (173190, ["wine", "red"], ["vinegar", "cooking"]),
    "spinach": (168462, ["spinach"], ["mustard", "new zealand", "souffle", "cooked", "frozen", "canned"]),
    "tomato": (170457, ["tomato"], ["sauce", "paste", "canned", "juice", "soup", "sun-dried", "green",
                                    "orange", "yellow", "catsup", "stewed"]),
    "cucumber": (168409, ["cucumber"], ["pickle", "sea cucumber"]),
    "lettuce": (169247, ["lettuce"], []),
    "onion": (170000, ["onion"], ["ring", "dehydrated", "soup", "powder", "frozen", "green", "welsh", "spring"]),
    "red_pepper": (170108, ["pepper", "red|bell"], ["hot", "chili", "jalapeno", "banana", "black", "sauteed",
                                                    "stuffed", "sauce"]),
    "mushrooms": (169251, ["mushroom"], ["soup", "canned", "dried", "stuffed"]),
    "tuna": (173709, ["tuna"], ["in oil", "salad", "raw", "dry heat"]),
    "shrimp": (175180, ["shrimp"], ["breaded", "fried", "cocktail"]),
    "black_beans": (173735, ["bean", "black"], ["raw", "soup", "refried", "sprouted"]),
    "lentils": (172421, ["lentil"], ["raw", "sprouted", "soup", "flour"]),
    "chickpeas": (173800, ["chickpea|garbanzo"], ["flour", "puffed", "raw", "hummus"]),
    "tofu": (172475, ["tofu"], ["fried", "dessert", "yogurt"]),
    "quinoa": (168917, ["quinoa", "cooked"], []),
    "bacon": (168322, ["bacon"], ["turkey", "bits", "rendered fat", "canadian", "meatless", "raw", "unprepared"]),
    "sausage": (174578, ["sausage"], ["turkey", "chicken", "meatless", "vienna", "gravy", "biscuit", "egg", "pizza"]),
    "ham": (173864, ["ham"], ["turkey", "burger", "sandwich", "salad", "spread", "croissant"]),
    "turkey_breast": (171496, ["turkey", "breast"], ["ham", "bologna", "sausage", "ground"]),
    "pizza": (173292, ["pizza", "cheese"], ["pepperoni", "sausage", "meat", "supreme", "vegetable"]),
    "cornflakes": (174648, ["corn flake"], ["frosted", "bar", "crust", "bran"]),
    "granola": (171646, ["granola"], ["bar", "bites", "parfait", "muffin"]),
    "mayo": (171009, ["mayonnaise"], ["light", "low calorie", "reduced fat", "tofu"]),
    "ketchup": (168556, ["catsup|ketchup"], []),
    "hummus": (174289, ["hummus"], []),
    "ranch": (173592, ["ranch"], ["fat-free", "reduced fat"]),
    "dark_chocolate": (170273, ["chocolate", "dark"], ["milk", "syrup", "cookie", "pudding", "drink"]),
    "potato_chips": (169677, ["potato", "chip"], ["tortilla", "fat free", "reduced fat", "barbecue", "sour cream", "cheese"]),
    "fries": (170698, ["potato", "french fr"], ["sweet"]),
    "popcorn": (167959, ["popcorn"], ["chicken", "caramel", "cheese", "kettle"]),
    "croissant": (174987, ["croissant"], ["egg", "cheese", "ham", "sausage", "bacon", "apple", "chocolate"]),
    "bagel": (174899, ["bagel"], ["chips", "cinnamon", "egg"]),
    "tortilla": (175037, ["tortilla", "flour|wheat"], ["chips", "corn", "mix"]),
    "pancakes": (175009, ["pancake"], ["syrup", "potato"]),
    "cookie": (172717, ["cookie", "chocolate chip"], ["dough", "dry mix", "sandwich", "marshmallow", "special dietary"]),
    "ice_cream": (167575, ["ice cream", "vanilla"], ["light", "fat free", "sandwich", "cone", "no sugar"]),
    "crispbread": (172739, ["rye", "crispbread|cracker|wafer"], ["seasoned"]),
}


def I(raw, food, qty, unit, grams, src, vague=False, aliases=()):
    """One expected item. ``qty``/``unit`` are what the user said; ``grams`` is the reference weight."""
    return dict(raw=raw, food=food, quantity=qty, unit=unit, grams=round(grams, 1),
                grams_source=src, vague=vague, aliases=list(aliases))


def vol(ml, cup_grams):
    return ml * cup_grams / CUP_ML


MEALS = [
    # ------------------------------------------------------------------ dev
    ("d01", "dev", "2 large eggs and a slice of white toast with butter", [
        I("eggs", "egg", 2, "large", 100, "USDA: 1 large = 50 g"),
        I("toast", "toast_white", 1, "slice", 22, "USDA: 1 slice toasted = 22 g"),
        I("butter", "butter", None, None, 5, "USDA: 1 pat = 5 g", vague=True),
    ]),
    ("d02", "dev", "a medium banana", [
        I("banana", "banana", 1, "medium", 118, "USDA: 1 medium = 118 g"),
    ]),
    ("d03", "dev", "150g grilled chicken breast with 200 g cooked white rice", [
        I("chicken breast", "chicken_breast", 150, "g", 150, "stated"),
        I("rice", "rice_white", 200, "g", 200, "stated"),
    ]),
    ("d04", "dev", "oatmeal made with 1 dl oats and 2 dl milk", [
        I("oats", "oats", 1, "dl", vol(100, 81), "USDA: 1 cup = 81 g"),
        I("milk", "milk", 2, "dl", vol(200, 244), "USDA: 1 cup = 244 g"),
    ]),
    ("d05", "dev", "an apple and a tablespoon of peanut butter", [
        I("apple", "apple", 1, "medium", 182, "USDA: 1 medium = 182 g"),
        I("peanut butter", "peanut_butter", 1, "tbsp", 16, "USDA: 2 tbsp = 32 g"),
    ]),
    ("d06", "dev", "two slices of whole wheat bread with 2 slices of ham and a slice of cheddar", [
        I("whole wheat bread", "bread_ww", 2, "slice", 64, "USDA: 1 slice = 32 g"),
        I("ham", "ham", 2, "slice", 56, "USDA: 1 slice = 28 g"),
        I("cheddar", "cheddar_slice", 1, "slice", 21, "USDA: 1 slice (3/4 oz) = 21 g"),
    ]),
    ("d07", "dev", "a cup of black coffee", [
        I("coffee", "coffee", 1, "cup", 237, "USDA: 1 cup (8 fl oz) = 237 g"),
    ]),
    ("d08", "dev", "greek yogurt 170g with 50 grams of blueberries and a teaspoon of honey", [
        I("greek yogurt", "greek_yogurt", 170, "g", 170, "stated"),
        I("blueberries", "blueberries", 50, "g", 50, "stated"),
        I("honey", "honey", 1, "tsp", 7, "USDA: 1 tbsp = 21 g"),
    ]),
    ("d09", "dev", "salmon fillet 180 g, a baked potato and some steamed broccoli", [
        I("salmon", "salmon", 180, "g", 180, "stated"),
        I("baked potato", "potato_baked", 1, "medium", 173, "USDA: 1 medium potato = 173 g"),
        I("broccoli", "broccoli_cooked", None, None, 78, "USDA: 1/2 cup chopped = 78 g", vague=True),
    ]),
    ("d10", "dev", "2 dl of orange juice", [
        I("orange juice", "orange_juice", 2, "dl", vol(200, 248), "USDA: 1 cup = 248 g"),
    ]),
    ("d11", "dev", "i had like three scrambled eggs and two pieces of bacon this morning", [
        I("scrambled eggs", "egg_scrambled", 3, "large", 183, "USDA: 1 large scrambled = 61 g"),
        I("bacon", "bacon", 2, "slice", 23, "USDA: 1 slice = 11.5 g"),
    ]),
    ("d12", "dev", "a handful of almonds", [
        I("almonds", "almonds", None, None, 28.35, "USDA: 1 oz (23 kernels)", vague=True),
    ]),
    ("d13", "dev", "a can of coke", [
        I("coke", "cola", 1, "can", 370, "USDA: 1 can (12 fl oz) = 370 g", aliases=["cola"]),
    ]),
    ("d14", "dev", "spaghetti with ground beef, about 2 cups of pasta and 100g of beef", [
        I("pasta", "pasta", 2, "cup", 248, "USDA: 1 cup spaghetti = 124 g", aliases=["spaghetti"]),
        I("ground beef", "ground_beef", 100, "g", 100, "stated"),
    ]),
    ("d15", "dev", "an avocado on two slices of toast", [
        I("avocado", "avocado", 1, "whole", 201, "USDA: 1 avocado = 201 g"),
        I("toast", "toast_any", 2, "slice", 44, "USDA: 1 slice toasted = 22 g"),
    ]),
    ("d16", "dev", "a glass of red wine", [
        I("red wine", "wine_red", 1, "glass", 147, "USDA: 1 serving (5 fl oz) = 147 g"),
    ]),
    ("d17", "dev", "pizza, 2 slices", [
        I("pizza", "pizza", 2, "slice", 214, "USDA: 1 slice (14\" pizza) = 107 g"),
    ]),
    ("d18", "dev", "I went for a run and then had a shower", []),
    ("d19", "dev", "a cup of brown rice and half a cup of black beans", [
        I("brown rice", "rice_brown", 1, "cup", 202, "USDA: 1 cup = 202 g"),
        I("black beans", "black_beans", 0.5, "cup", 86, "USDA: 1 cup = 172 g"),
    ]),
    ("d20", "dev", "1 tbsp olive oil", [
        I("olive oil", "olive_oil", 1, "tbsp", 13.5, "USDA: 1 tbsp = 13.5 g"),
    ]),
    ("d21", "dev", "a medium sweet potato and 120g tofu", [
        I("sweet potato", "sweet_potato", 1, "medium", 114, "USDA: 1 medium = 114 g"),
        I("tofu", "tofu", 120, "g", 120, "stated"),
    ]),
    ("d22", "dev", "3 kiwis", [
        I("kiwis", "kiwi", 3, "piece", 207, "USDA: 1 fruit = 69 g", aliases=["kiwi"]),
    ]),
    ("d23", "dev", "a bagel with cream cheese", [
        I("bagel", "bagel", 1, "piece", 99, "USDA: 1 bagel = 99 g"),
        I("cream cheese", "cream_cheese", None, None, 29, "USDA: 2 tbsp = 29 g", vague=True),
    ]),
    ("d24", "dev", "two bottles of beer", [
        I("beer", "beer", 2, "bottle", 712, "USDA: 1 can/bottle (12 fl oz) = 356 g"),
    ]),
    ("d25", "dev", "en kopp te och två knäckebröd med smör", [
        I("te", "tea", 1, "cup", 237, "USDA: 1 cup = 237 g", aliases=["tea"]),
        I("knäckebröd", "crispbread", 2, "piece", 20, "USDA: 1 crispbread = 10 g", aliases=["crispbread"]),
        I("smör", "butter", None, None, 10, "USDA: 2 pats = 10 g", vague=True, aliases=["butter"]),
    ]),
    ("d26", "dev", "a mango and a pear", [
        I("mango", "mango", 1, "piece", 336, "USDA: 1 fruit without refuse = 336 g"),
        I("pear", "pear", 1, "medium", 178, "USDA: 1 medium = 178 g"),
    ]),
    ("d27", "dev", "300 ml whole milk", [
        I("whole milk", "milk", 300, "ml", vol(300, 244), "USDA: 1 cup = 244 g"),
    ]),
    ("d28", "dev", "two chocolate chip cookies", [
        I("chocolate chip cookies", "cookie", 2, "piece", 30, "USDA: 1 cookie = 15 g"),
    ]),
    ("d29", "dev", "a roasted chicken thigh with a cup of quinoa", [
        I("chicken thigh", "chicken_thigh", 1, "piece", 116, "USDA: 1 thigh without skin = 116 g"),
        I("quinoa", "quinoa", 1, "cup", 185, "USDA: 1 cup = 185 g"),
    ]),
    ("d30", "dev", "10 grapes and a slice of swiss cheese", [
        I("grapes", "grapes", 10, "piece", 49, "USDA: 10 grapes = 49 g"),
        I("swiss cheese", "swiss", 1, "slice", 28, "USDA: 1 slice (1 oz) = 28 g"),
    ]),
    # ----------------------------------------------------------------- test
    ("t01", "test", "3 eggs and toast", [
        I("eggs", "egg", 3, "piece", 150, "USDA: 1 large = 50 g (large assumed)"),
        I("toast", "toast_any", None, None, 22, "USDA: 1 slice toasted = 22 g", vague=True),
    ]),
    ("t02", "test", "a small apple", [
        I("apple", "apple", 1, "small", 149, "USDA: 1 small = 149 g"),
    ]),
    ("t03", "test", "250 grams of cottage cheese", [
        I("cottage cheese", "cottage", 250, "g", 250, "stated"),
    ]),
    ("t04", "test", "half an avocado with a tomato and some cucumber", [
        I("avocado", "avocado", 0.5, "piece", 100.5, "USDA: 1 avocado = 201 g"),
        I("tomato", "tomato", 1, "medium", 123, "USDA: 1 medium = 123 g"),
        I("cucumber", "cucumber", None, None, 52, "USDA: 1/2 cup slices = 52 g", vague=True),
    ]),
    ("t05", "test", "a big bowl of corn flakes with 2.5 dl milk", [
        I("corn flakes", "cornflakes", None, None, 42, "USDA: 1 cup = 28 g; big bowl = 1.5 cups", vague=True),
        I("milk", "milk", 2.5, "dl", vol(250, 244), "USDA: 1 cup = 244 g"),
    ]),
    ("t06", "test", "200g salmon and 2 cups of cooked white rice", [
        I("salmon", "salmon", 200, "g", 200, "stated"),
        I("white rice", "rice_white", 2, "cup", 316, "USDA: 1 cup = 158 g"),
    ]),
    ("t07", "test", "a tuna sandwich with mayo", [
        I("bread", "toast_any", None, None, 58, "USDA: 2 slices white bread = 58 g", vague=True, aliases=["sandwich"]),
        I("tuna", "tuna", None, None, 85, "USDA: 3 oz = 85 g", vague=True),
        I("mayo", "mayo", None, None, 13.8, "USDA: 1 tbsp = 13.8 g", vague=True, aliases=["mayonnaise"]),
    ]),
    ("t08", "test", "a banana and a cup of strawberries", [
        I("banana", "banana", 1, "medium", 118, "USDA: 1 medium = 118 g"),
        I("strawberries", "strawberries", 1, "cup", 144, "USDA: 1 cup whole = 144 g"),
    ]),
    ("t09", "test", "1 cup of cooked lentils and 1/2 cup of chickpeas", [
        I("lentils", "lentils", 1, "cup", 198, "USDA: 1 cup = 198 g"),
        I("chickpeas", "chickpeas", 0.5, "cup", 82, "USDA SR boiled chickpeas: 1 cup = 164 g"),
    ]),
    ("t10", "test", "two pancakes with maple syrup", [
        I("pancakes", "pancakes", 2, "piece", 154, "USDA: 1 pancake (6\" dia) = 77 g"),
        I("maple syrup", "maple_syrup", None, None, 40, "USDA: 2 tbsp = 40 g", vague=True),
    ]),
    ("t11", "test", "4 strips of bacon and 2 fried eggs", [
        I("bacon", "bacon", 4, "slice", 46, "USDA: 1 slice = 11.5 g"),
        I("fried eggs", "egg_fried", 2, "large", 92, "USDA: 1 large fried = 46 g"),
    ]),
    ("t12", "test", "a large orange", [
        I("orange", "orange", 1, "large", 184, "USDA: 1 large = 184 g"),
    ]),
    ("t13", "test", "100 g of dark chocolate", [
        I("dark chocolate", "dark_chocolate", 100, "g", 100, "stated"),
    ]),
    ("t14", "test", "a small bag of potato chips", [
        I("potato chips", "potato_chips", 1, "bag", 28.35, "USDA: 1 oz (small single-serve bag)"),
    ]),
    ("t15", "test", "medium fries and a large coke", [
        I("fries", "fries", 1, "medium", 117, "USDA: 1 medium serving = 117 g"),
        I("coke", "cola", 1, "large", 984, "USDA: 1 large drink (32 fl oz) = 984 g", aliases=["cola"]),
    ]),
    ("t16", "test", "a cup of air popped popcorn", [
        I("popcorn", "popcorn", 1, "cup", 8, "USDA: 1 cup = 8 g"),
    ]),
    ("t17", "test", "2 tbsp of raisins and 30 g walnuts", [
        I("raisins", "raisins", 2, "tbsp", 18.1, "USDA: 1 cup (16 tbsp) = 145 g"),
        I("walnuts", "walnuts", 30, "g", 30, "stated"),
    ]),
    ("t18", "test", "150 g of shrimp and a tablespoon of butter", [
        I("shrimp", "shrimp", 150, "g", 150, "stated"),
        I("butter", "butter", 1, "tbsp", 14.2, "USDA: 1 tbsp = 14.2 g"),
    ]),
    ("t19", "test", "a croissant and a cup of coffee with milk", [
        I("croissant", "croissant", 1, "piece", 57, "USDA: 1 medium croissant = 57 g"),
        I("coffee", "coffee", 1, "cup", 237, "USDA: 1 cup = 237 g"),
        I("milk", "milk", None, None, 30.5, "USDA: 1 fl oz = 30.5 g", vague=True),
    ]),
    ("t20", "test", "turkey breast 120 g, lettuce and one tomato", [
        I("turkey breast", "turkey_breast", 120, "g", 120, "stated"),
        I("lettuce", "lettuce", None, None, 47, "USDA: 1 cup shredded = 47 g", vague=True),
        I("tomato", "tomato", 1, "medium", 123, "USDA: 1 medium = 123 g"),
    ]),
    ("t21", "test", "a flour tortilla with 100g ground beef and 30 g cheddar", [
        I("flour tortilla", "tortilla", 1, "piece", 49, "USDA: 1 tortilla (7-8\") = 49 g"),
        I("ground beef", "ground_beef", 100, "g", 100, "stated"),
        I("cheddar", "cheddar", 30, "g", 30, "stated"),
    ]),
    ("t22", "test", "3 tablespoons of hummus with carrots", [
        I("hummus", "hummus", 3, "tbsp", 45, "USDA: 1 tbsp = 15 g"),
        I("carrots", "carrot", None, None, 61, "USDA: 1 medium = 61 g", vague=True),
    ]),
    ("t23", "test", "a scoop of vanilla ice cream", [
        I("vanilla ice cream", "ice_cream", 1, "scoop", 66, "USDA: 1/2 cup = 66 g"),
    ]),
    ("t24", "test", "a slice of pineapple and a cup of watermelon", [
        I("pineapple", "pineapple", 1, "slice", 84, "USDA: 1 slice (3-1/2\" x 3/4\") = 84 g"),
        I("watermelon", "watermelon", 1, "cup", 152, "USDA: 1 cup diced = 152 g"),
    ]),
    ("t25", "test", "i ate four mushrooms and half a red pepper", [
        I("mushrooms", "mushrooms", 4, "piece", 72, "USDA: 1 medium = 18 g"),
        I("red pepper", "red_pepper", 0.5, "piece", 59.5, "USDA: 1 medium = 119 g"),
    ]),
    ("t26", "test", "smoked salmon 50g on a bagel", [
        I("smoked salmon", "smoked_salmon", 50, "g", 50, "stated"),
        I("bagel", "bagel", 1, "piece", 99, "USDA: 1 bagel = 99 g"),
    ]),
    ("t27", "test", "a cup of tea with a teaspoon of sugar", [
        I("tea", "tea", 1, "cup", 237, "USDA: 1 cup = 237 g"),
        I("sugar", "sugar", 1, "tsp", 4.2, "USDA: 1 tsp = 4.2 g"),
    ]),
    ("t28", "test", "had 2 boiled eggs and a cup of spinach", [
        I("boiled eggs", "egg_boiled", 2, "piece", 100, "USDA: 1 large = 50 g"),
        I("spinach", "spinach", 1, "cup", 30, "USDA: 1 cup = 30 g"),
    ]),
    ("t29", "test", "one onion fried in 1 tablespoon of canola oil", [
        I("onion", "onion", 1, "piece", 110, "USDA: 1 medium = 110 g"),
        I("canola oil", "canola_oil", 1, "tbsp", 14, "USDA: 1 tbsp = 14 g"),
    ]),
    ("t30", "test", "100g mozzarella and 2 tomatoes with a tbsp of olive oil", [
        I("mozzarella", "mozzarella", 100, "g", 100, "stated"),
        I("tomatoes", "tomato", 2, "piece", 246, "USDA: 1 medium = 123 g"),
        I("olive oil", "olive_oil", 1, "tbsp", 13.5, "USDA: 1 tbsp = 13.5 g"),
    ]),
    ("t31", "test", "8 oz of roasted turkey breast", [
        I("turkey breast", "turkey_breast", 8, "oz", 226.8, "stated (8 x 28.35 g)"),
    ]),
    ("t32", "test", "a pound of strawberries", [
        I("strawberries", "strawberries", 1, "lb", 453.6, "stated (1 lb)"),
    ]),
    ("t33", "test", "a cup of granola with plain yogurt", [
        I("granola", "granola", 1, "cup", 122, "USDA: 1 cup = 122 g"),
        I("plain yogurt", "yogurt_plain", None, None, 170, "USDA: 1 container (6 oz) = 170 g", vague=True),
    ]),
    ("t34", "test", "a handful of cashews", [
        I("cashews", "cashews", None, None, 28.35, "USDA: 1 oz", vague=True),
    ]),
    ("t35", "test", "30g peanuts and a beer", [
        I("peanuts", "peanuts", 30, "g", 30, "stated"),
        I("beer", "beer", 1, "can", 356, "USDA: 1 can (12 fl oz) = 356 g"),
    ]),
    ("t36", "test", "2 pork sausage links and a slice of toast", [
        I("sausage", "sausage", 2, "link", 46, "USDA: 1 link = 23 g"),
        I("toast", "toast_any", 1, "slice", 22, "USDA: 1 slice toasted = 22 g"),
    ]),
    ("t37", "test", "half a cup of cooked quinoa with half a cup of black beans", [
        I("quinoa", "quinoa", 0.5, "cup", 92.5, "USDA: 1 cup = 185 g"),
        I("black beans", "black_beans", 0.5, "cup", 86, "USDA: 1 cup = 172 g"),
    ]),
    ("t38", "test", "Today I'm feeling great, nothing to report", []),
    ("t39", "test", "2 glasses of milk", [
        I("milk", "milk", 2, "glass", 488, "USDA: 1 cup (8 fl oz glass) = 244 g"),
    ]),
    ("t40", "test", "a baked potato with 2 tbsp of ranch dressing", [
        I("baked potato", "potato_baked", 1, "medium", 173, "USDA: 1 medium potato = 173 g"),
        I("ranch dressing", "ranch", 2, "tbsp", 30, "USDA: 1 tbsp = 15 g"),
    ]),
    ("t41", "test", "två ägg och en banan", [
        I("ägg", "egg", 2, "piece", 100, "USDA: 1 large = 50 g", aliases=["egg", "eggs"]),
        I("banan", "banana", 1, "piece", 118, "USDA: 1 medium = 118 g", aliases=["banana"]),
    ]),
    ("t42", "test", "3 dl kokt ris och 150 g kycklingfilé", [
        I("kokt ris", "rice_white", 3, "dl", vol(300, 158), "USDA: 1 cup = 158 g", aliases=["rice", "cooked rice"]),
        I("kycklingfilé", "chicken_breast", 150, "g", 150, "stated", aliases=["chicken breast", "chicken fillet"]),
    ]),
    ("t43", "test", "a pear and a kiwi", [
        I("pear", "pear", 1, "piece", 178, "USDA: 1 medium = 178 g"),
        I("kiwi", "kiwi", 1, "piece", 69, "USDA: 1 fruit = 69 g"),
    ]),
    ("t44", "test", "1 cup cooked broccoli and 2 carrots", [
        I("broccoli", "broccoli_cooked", 1, "cup", 156, "USDA: 1/2 cup chopped = 78 g"),
        I("carrots", "carrot", 2, "piece", 122, "USDA: 1 medium = 61 g"),
    ]),
    ("t45", "test", "50 g of parmesan on 2 cups of pasta", [
        I("parmesan", "parmesan", 50, "g", 50, "stated"),
        I("pasta", "pasta", 2, "cup", 248, "USDA: 1 cup spaghetti = 124 g"),
    ]),
    ("t46", "test", "toast with jam and a glass of orange juice", [
        I("toast", "toast_any", None, None, 22, "USDA: 1 slice toasted = 22 g", vague=True),
        I("jam", "jam", None, None, 20, "USDA: 1 tbsp = 20 g", vague=True),
        I("orange juice", "orange_juice", 1, "glass", 248, "USDA: 1 cup = 248 g"),
    ]),
    ("t47", "test", "I'm not hungry, skipped lunch", []),
    ("t48", "test", "a slice of pizza and a can of coke", [
        I("pizza", "pizza", 1, "slice", 107, "USDA: 1 slice (14\" pizza) = 107 g"),
        I("coke", "cola", 1, "can", 370, "USDA: 1 can (12 fl oz) = 370 g", aliases=["cola"]),
    ]),
]


NUTRIENT_NAMES = {
    "calories": ["Energy", "Energy (Atwater General Factors)", "Energy (Atwater Specific Factors)"],
    "protein": ["Protein"],
    "fat": ["Total lipid (fat)"],
    "carbs": ["Carbohydrate, by difference"],
}
NUTRIENT_UNITS = {"calories": "kcal", "protein": "g", "fat": "g", "carbs": "g"}


def _per_100g(food: dict) -> dict:
    values = {}
    for key, names in NUTRIENT_NAMES.items():
        for name in names:
            hit = next((n.get("amount") for n in food.get("foodNutrients", [])
                        if n.get("nutrient", {}).get("name") == name
                        and n.get("nutrient", {}).get("unitName") == NUTRIENT_UNITS[key]
                        and n.get("amount") is not None), None)
            if hit is not None:
                values[key] = float(hit)
                break
        if key not in values:
            raise ValueError(f"{food['fdcId']} has no {key}")
    return values


def fetch_reference_foods(ids):
    foods = {}
    ids = sorted(set(ids))
    for i in range(0, len(ids), 20):
        response = requests.post(
            "https://api.nal.usda.gov/fdc/v1/foods",
            params={"api_key": USDA_API_KEY},
            json={"fdcIds": ids[i:i + 20], "format": "full"},
            timeout=60,
        )
        response.raise_for_status()
        for food in response.json():
            foods[food["fdcId"]] = {"description": food["description"], **_per_100g(food)}
    missing = set(ids) - set(foods)
    if missing:
        raise ValueError(f"USDA did not return {missing}")
    return foods


def main():
    refs = fetch_reference_foods(fdc for fdc, _, _ in FOODS.values())
    meals = []
    for meal_id, split, text, items in MEALS:
        out_items = []
        for item in items:
            fdc, include, exclude = FOODS[item["food"]]
            ref = refs[fdc]
            factor = item["grams"] / 100
            out_items.append({
                **item,
                "ref_fdc_id": fdc,
                "ref_description": ref["description"],
                "match_include": include,
                "match_exclude": exclude,
                "calories": round(ref["calories"] * factor, 1),
                "protein_g": round(ref["protein"] * factor, 1),
                "carbs_g": round(ref["carbs"] * factor, 1),
                "fat_g": round(ref["fat"] * factor, 1),
            })
        meals.append({"id": meal_id, "split": split, "text": text, "items": out_items})

    OUT.write_text(json.dumps({"version": 1, "meals": meals}, indent=2, ensure_ascii=False) + "\n")
    n_items = sum(len(m["items"]) for m in meals)
    print(f"wrote {len(meals)} meals / {n_items} items to {OUT}")
    for split in ("dev", "test"):
        ms = [m for m in meals if m["split"] == split]
        print(f"  {split}: {len(ms)} meals, {sum(len(m['items']) for m in ms)} items")


if __name__ == "__main__":
    main()
