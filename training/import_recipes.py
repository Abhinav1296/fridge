"""Import ~1,000+ real recipes from the Food.com dump into the app's recipe corpus.

Build-time only (needs pandas). Reads ``data/raw/RAW_recipes.csv`` (columns ``name``,
``minutes``, ``tags``, ``calories``, ``steps``, ``ingredients``), keeps the 39 hand-written
recipes already in ``data/recipes.json`` untouched, and appends cleaned imports:

* **Mostly Indian** — every usable Food.com recipe tagged ``indian``/``pakistani`` (best
  first), then a smaller global set (Italian, Mexican, Chinese, Thai, breakfast, salads…)
  so roughly 80 % of the imports are Indian.
* **Ingredients** are split into ``ingredients`` (what the fridge is matched against,
  as canonical tokens the app already understands — "boneless chicken breasts" →
  ``chicken``) and ``pantry`` (salt, oil, spices… assumed on hand, shown in cook mode).
* **Safety fields** for the household rules: ``contains`` lists allergen/diet groups found
  anywhere in the raw ingredient text (so "almond flour" still counts as a nut, "coconut
  milk" does not count as dairy), and ``diet`` is ``veg`` / ``egg`` / ``non-veg``.
* **Honesty flags**: ``diet_estimated`` (always — worked out from ingredients),
  ``time_estimated`` (when the dataset's minutes were missing or absurd) and
  ``calories_source`` say what came from the dataset and what we estimated.

Usage::

    python -m training.import_recipes --vocab path/to/vocab.json [--indian 1000 --global 250]

``--vocab`` is a JSON list of ingredient phrases the trained embeddings know (the full
34k candidate vocabulary); an ingredient is only kept as a matchable token if the model
knows it, so every imported ingredient has a vector.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
from typing import Any

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.join(_HERE, os.pardir)
_RECIPES = os.path.join(_ROOT, "data", "recipes.json")
_ALIASES = os.path.join(_ROOT, "data", "ingredient_aliases.json")
_RAW = os.path.join(_ROOT, "data", "raw", "RAW_recipes.csv")

# --- Lexicons -------------------------------------------------------------------

# Assumed on hand: never matched against the fridge, never "missing", listed as pantry.
PANTRY_WORDS = {
    "salt", "water", "sugar", "oil", "ghee", "vinegar", "soy sauce", "baking soda",
    "baking powder", "pepper", "black pepper", "white pepper", "peppercorns",
    "turmeric", "cumin", "cumin seed", "cumin seeds", "coriander powder", "ground coriander",
    "coriander seed", "coriander seeds", "garam masala", "chili powder", "chilli powder",
    "red chili powder", "red chilli powder", "cayenne", "cayenne pepper", "paprika",
    "mustard seed", "mustard seeds", "black mustard seeds", "fenugreek seeds", "fenugreek",
    "asafoetida", "hing", "ajwain", "carom seeds", "curry leaves", "curry leaf", "bay leaf",
    "bay leaves", "cardamom", "cardamom pods", "green cardamom", "cloves", "clove",
    "cinnamon", "cinnamon stick", "fennel seed", "fennel seeds", "nutmeg", "saffron",
    "amchur", "mango powder", "kasuri methi", "dried fenugreek leaves", "black salt",
    "chaat masala", "curry powder", "red pepper flakes", "dried red chilies",
    "dried red chili", "whole dried red chilies", "kashmiri chili powder", "nigella seeds",
    "kalonji", "star anise", "mace", "poppy seeds", "sambar powder", "rasam powder",
    "tandoori masala", "tikka masala paste", "spices", "salt and pepper", "cornstarch",
    "cornflour", "corn starch", "honey", "jaggery", "brown sugar", "powdered sugar",
    "vanilla", "vanilla extract", "food coloring", "ice", "ice cubes", "cooking spray",
    "garlic powder", "onion powder", "ginger powder", "ground ginger", "dried oregano",
    "oregano", "dried basil", "thyme", "dried thyme", "italian seasoning", "kosher salt",
    "sea salt", "ground black pepper", "fresh ground black pepper", "salt & pepper",
}

# Last words that make any phrase a pantry item ("smoked paprika", "chicken stock",
# "tikka masala paste", "black peppercorns"). Checked after SPECIAL, so "ginger paste" and
# "tomato sauce" are still real ingredients.
_PANTRY_HEADS = {
    "oil", "powder", "masala", "paste", "stock", "broth", "bouillon", "peppercorn",
    "peppercorns", "seed", "seeds", "extract", "sauce", "seasoning", "flakes", "essence",
    "spice", "spices", "salt", "sugar", "vinegar", "ketchup", "mayonnaise", "mustard",
    "cube", "cubes", "granules", "chutney", "pickle", "concentrate", "food color",
    "baking powder", "curry paste",
}

# Words that never change what an ingredient *is* — stripped before lookup.
QUALIFIERS = {
    "fresh", "freshly", "frozen", "dried", "dry", "raw", "ripe", "chopped", "minced",
    "grated", "shredded", "sliced", "diced", "crushed", "ground", "whole", "boneless",
    "skinless", "large", "small", "medium", "big", "finely", "roughly", "thinly",
    "cooked", "boiled", "canned", "tinned", "organic", "lean", "plain", "unsalted",
    "salted", "low-fat", "lowfat", "nonfat", "fat-free", "light", "extra", "virgin",
    "extra-virgin", "pure", "good", "quality", "baby", "young", "tender", "firm",
    "packed", "peeled", "deseeded", "seeded", "trimmed", "halved", "quartered",
}

# Phrase → canonical app token, applied before head-noun collapsing. Covers the cases a
# naive "last word" rule would get dangerously wrong (coconut milk is not milk).
SPECIAL = {
    "coconut milk": "coconut_milk", "light coconut milk": "coconut_milk",
    "almond milk": "almond_milk", "soy milk": "soy_milk", "peanut butter": "peanut_butter",
    "sweet potato": "sweet_potato", "sweet potatoes": "sweet_potato",
    "green beans": "beans", "french beans": "beans", "string beans": "beans",
    "red kidney beans": "rajma", "kidney beans": "rajma", "kidney bean": "rajma",
    "chickpeas": "chickpea", "garbanzo beans": "chickpea", "chick peas": "chickpea",
    "garbanzo bean": "chickpea", "kabuli chana": "chickpea",
    "chickpea flour": "besan", "gram flour": "besan", "besan flour": "besan",
    "cilantro": "coriander", "cilantro leaves": "coriander", "fresh cilantro": "coriander",
    "coriander leaves": "coriander", "fresh coriander": "coriander",
    "green chilies": "green_chili", "green chili": "green_chili", "green chilis": "green_chili",
    "green chillies": "green_chili", "green chilli": "green_chili", "green chile": "green_chili",
    "green chiles": "green_chili", "serrano chilies": "green_chili", "serrano chili": "green_chili",
    "serrano pepper": "green_chili", "jalapeno": "green_chili", "jalapenos": "green_chili",
    "jalapeno pepper": "green_chili", "thai chilies": "green_chili", "hot green chili": "green_chili",
    "bell pepper": "capsicum", "bell peppers": "capsicum", "green bell pepper": "capsicum",
    "red bell pepper": "capsicum", "yellow bell pepper": "capsicum", "green pepper": "capsicum",
    "red pepper": "capsicum", "capsicums": "capsicum",
    "plain yogurt": "yogurt", "yoghurt": "yogurt", "curd": "yogurt", "curds": "yogurt",
    "greek yogurt": "yogurt", "dahi": "yogurt", "low-fat yogurt": "yogurt",
    "heavy cream": "cream", "whipping cream": "cream", "double cream": "cream",
    "single cream": "cream", "sour cream": "cream", "half-and-half": "cream",
    "heavy whipping cream": "cream", "light cream": "cream",
    "all-purpose flour": "flour", "plain flour": "flour", "flour": "flour", "maida": "flour",
    "whole wheat flour": "flour", "atta": "flour", "wheat flour": "flour",
    "self-rising flour": "flour", "chapati flour": "flour",
    "basmati rice": "rice", "long grain rice": "rice", "white rice": "rice",
    "brown rice": "rice", "long-grain rice": "rice", "jasmine rice": "rice",
    "cooked rice": "rice", "rice": "rice",
    "eggs": "egg", "egg": "egg", "egg whites": "egg", "egg white": "egg", "egg yolks": "egg",
    "egg yolk": "egg", "hard-boiled eggs": "egg", "hard-boiled egg": "egg",
    "spring onions": "spring_onion", "green onions": "spring_onion", "scallions": "spring_onion",
    "green onion": "spring_onion", "scallion": "spring_onion", "spring onion": "spring_onion",
    "red onion": "onion", "red onions": "onion", "white onion": "onion", "yellow onion": "onion",
    "onions": "onion", "onion": "onion", "shallots": "onion", "shallot": "onion",
    "tomatoes": "tomato", "tomato": "tomato", "plum tomatoes": "tomato", "roma tomatoes": "tomato",
    "cherry tomatoes": "tomato", "diced tomatoes": "tomato", "crushed tomatoes": "tomato",
    "tomato puree": "tomato", "tomato paste": "tomato", "tomato sauce": "tomato",
    "garlic": "garlic", "garlic cloves": "garlic", "garlic clove": "garlic",
    "garlic paste": "garlic", "ginger": "ginger", "gingerroot": "ginger", "fresh ginger": "ginger",
    "ginger paste": "ginger", "ginger root": "ginger", "ginger-garlic paste": "ginger",
    "ginger garlic paste": "ginger",
    "potatoes": "potato", "potato": "potato", "baby potatoes": "potato", "new potatoes": "potato",
    "russet potatoes": "potato", "red potatoes": "potato",
    "frozen peas": "peas", "green peas": "peas", "peas": "peas", "pea": "peas",
    "spinach": "spinach", "baby spinach": "spinach", "spinach leaves": "spinach", "palak": "spinach",
    "cauliflower": "cauliflower", "cauliflower florets": "cauliflower", "gobi": "cauliflower",
    "eggplant": "eggplant", "eggplants": "eggplant", "aubergine": "eggplant", "brinjal": "eggplant",
    "okra": "okra", "bhindi": "okra", "lady finger": "okra", "ladies finger": "okra",
    "carrots": "carrot", "carrot": "carrot", "cabbage": "cabbage", "mushrooms": "mushroom",
    "mushroom": "mushroom", "button mushrooms": "mushroom", "cucumber": "cucumber",
    "cucumbers": "cucumber", "lemon": "lemon", "lemons": "lemon", "lemon juice": "lemon",
    "lime": "lemon", "lime juice": "lemon", "limes": "lemon", "fresh lemon juice": "lemon",
    "fresh lime juice": "lemon", "mint": "mint", "mint leaves": "mint", "fresh mint": "mint",
    "fresh mint leaves": "mint", "paneer": "paneer", "paneer cheese": "paneer",
    "cottage cheese": "paneer", "panir": "paneer",
    "butter": "butter", "milk": "milk", "whole milk": "milk", "skim milk": "milk",
    "low-fat milk": "milk", "2% low-fat milk": "milk", "cheese": "cheese",
    "cheddar cheese": "cheese", "mozzarella cheese": "cheese", "parmesan cheese": "cheese",
    "cream cheese": "cheese", "feta cheese": "cheese", "mozzarella": "cheese",
    "chicken": "chicken", "chicken breasts": "chicken", "chicken breast": "chicken",
    "chicken thighs": "chicken", "chicken thigh": "chicken", "chicken drumsticks": "chicken",
    "chicken legs": "chicken", "chicken pieces": "chicken", "whole chicken": "chicken",
    "chicken breast halves": "chicken", "boneless skinless chicken breasts": "chicken",
    "boneless skinless chicken breast": "chicken", "chicken wings": "chicken",
    "boneless chicken": "chicken", "cooked chicken": "chicken",
    "lentils": "lentil", "red lentils": "masoor_dal", "masoor dal": "masoor_dal",
    "toor dal": "toor_dal", "arhar dal": "toor_dal", "tuvar dal": "toor_dal",
    "toovar dal": "toor_dal", "pigeon peas": "toor_dal", "moong dal": "moong_dal",
    "mung dal": "moong_dal", "yellow mung beans": "moong_dal", "split mung beans": "moong_dal",
    "urad dal": "urad_dal", "black gram": "urad_dal", "split black gram": "urad_dal",
    "chana dal": "chana_dal", "split chickpeas": "chana_dal", "bengal gram": "chana_dal",
    "yellow split peas": "chana_dal", "mung beans": "moong_dal",
    "semolina": "semolina", "sooji": "semolina", "suji": "semolina", "rava": "semolina",
    "cream of wheat": "semolina", "poha": "poha", "flattened rice": "poha",
    "beaten rice": "poha", "oats": "oats", "rolled oats": "oats", "bread": "bread",
    "white bread": "bread", "bread slices": "bread", "pasta": "pasta", "spaghetti": "pasta",
    "penne": "pasta", "macaroni": "pasta", "penne pasta": "pasta", "noodles": "noodles",
    "corn": "corn", "corn kernels": "corn", "sweet corn": "corn", "frozen corn": "corn",
    "peanuts": "peanut", "roasted peanuts": "peanut", "cashews": "cashew", "cashew nuts": "cashew",
    "almonds": "almond", "raisins": "raisin", "coconut": "coconut", "grated coconut": "coconut",
    "desiccated coconut": "coconut", "shredded coconut": "coconut", "fresh coconut": "coconut",
    "tofu": "tofu", "firm tofu": "tofu", "prawns": "prawn", "shrimp": "prawn", "shrimps": "prawn",
    "fish": "fish", "fish fillets": "fish", "white fish fillets": "fish", "lamb": "mutton",
    "mutton": "mutton", "goat meat": "mutton", "ground lamb": "mutton", "lamb chops": "mutton",
    "minced lamb": "mutton", "beef": "beef", "ground beef": "beef", "pork": "pork",
    "apple": "apple", "apples": "apple", "banana": "banana", "bananas": "banana",
    "mango": "mango", "mangoes": "mango", "mango pulp": "mango", "orange": "orange",
    "beetroot": "beetroot", "beets": "beetroot", "beet": "beetroot", "radish": "radish",
    "zucchini": "zucchini", "broccoli": "broccoli", "pumpkin": "pumpkin",
    "bottle gourd": "bottle_gourd", "lauki": "bottle_gourd", "bitter gourd": "bitter_gourd",
    "karela": "bitter_gourd", "fenugreek leaves": "methi", "methi leaves": "methi", "methi": "methi",
    "tamarind": "tamarind", "tamarind paste": "tamarind", "tamarind pulp": "tamarind",
    "coconut cream": "coconut_milk",
}

# Raw-text substrings that put a recipe in a diet/allergen group, whatever its tokens.
CONTAINS_RULES: dict[str, tuple[str, ...]] = {
    "meat": ("chicken", "mutton", "lamb", "goat", "beef", "pork", "bacon", "ham ", "sausage",
             "turkey", "veal", "meat", "keema", "pepperoni", "salami", "prosciutto", "chorizo"),
    "fish": ("fish", "salmon", "tuna", "cod", "tilapia", "pomfret", "anchov", "sardine",
             "mackerel", "haddock", "halibut", "trout", "surimi"),
    "shellfish": ("prawn", "shrimp", "crab", "lobster", "squid", "mussel", "clam", "oyster",
                  "scallop"),
    "egg": ("egg",),
    "dairy": ("milk", "butter", "cream", "paneer", "cheese", "yogurt", "yoghurt", "curd",
              "ghee", "khoa", "khoya", "mawa", "buttermilk", "whey", "dahi", "malai"),
    "nuts": ("almond", "cashew", "walnut", "pistachio", "hazelnut", "pecan", "macadamia",
             "pine nut", "nut "),
    "peanut": ("peanut",),
    "gluten": ("flour", "bread", "pasta", "noodle", "semolina", "wheat", "maida", "atta",
               "sooji", "suji", "rava", "spaghetti", "macaroni", "couscous", "barley",
               "breadcrumb", "tortilla", "pita", "naan", "cracker", "biscuit", "panko"),
    "soy": ("soy", "tofu", "edamame", "tempeh"),
    "sesame": ("sesame", "tahini"),
    "honey": ("honey",),
}
# Substrings that look like a group but are not ("coconut milk" is not dairy,
# "eggplant" is not egg, "butternut squash" is not butter, rice/chickpea flour is not wheat).
NOT_CONTAINS: dict[str, tuple[str, ...]] = {
    "dairy": ("coconut milk", "coconut cream", "almond milk", "soy milk", "oat milk",
              "rice milk", "cashew milk", "peanut butter", "butternut", "cocoa butter",
              "butter beans", "cream of tartar", "cream of wheat", "dairy-free",
              "non-dairy", "vegan butter", "nondairy", "coconut yogurt", "buttery",
              "butterhead", "cream style corn"),
    "egg": ("eggplant", "egg noodles", "eggless"),
    "gluten": ("rice flour", "chickpea flour", "gram flour", "besan", "corn flour",
               "cornflour", "almond flour", "coconut flour", "tapioca flour", "rice noodles",
               "gluten-free", "potato flour", "buckwheat", "rice bread", "breadfruit"),
    "nuts": ("coconut", "nutmeg", "butternut", "doughnut", "chestnut", "water chestnut",
             "peanut"),
    "fish": ("fish sauce",),  # still seafood-derived: handled below as fish anyway
    "meat": ("meatless", "mock meat", "vegetarian meat", "vegan", "chicken-flavored bouillon"),
}

NON_VEG_GROUPS = ("meat", "fish", "shellfish")

MEAL_TAGS = {
    "breakfast": "breakfast", "brunch": "breakfast", "main-dish": "dinner",
    "lunch": "lunch", "desserts": "dessert", "snacks": "snack", "appetizers": "snack",
    "beverages": "drink", "soups-stews": "soup", "salads": "salad", "side-dishes": "side",
    "breads": "bread", "rice": "rice", "curries": "curry", "lentils": "dal",
}

GLOBAL_TAGS = ("italian", "mexican", "chinese", "thai", "middle-eastern", "greek",
               "japanese", "vietnamese", "korean", "mediterranean")



# Ordered "family" rules: (substrings, exclusions, token). The first rule whose substring
# appears (and none of its exclusions) wins. Catches the long tail of variants
# ("natural yoghurt", "split red lentils", "king prawns", "roma tomato").
FAMILIES: list[tuple[tuple[str, ...], tuple[str, ...], str]] = [
    (("water",), ("watermelon", "water chestnut", "rose water"), "@pantry"),
    (("salt and", "salt pepper", "cooking spray", "msg", "yeast", "molasses", "syrup",
      "dressing", "relish", "brandy", "wine", "rum", "liquid", "food coloring", "zest",
      "clarified butter", "margarine", "soup mix", "cream of chicken soup", "gelatin"),
     (), "@pantry"),
    (("green chil", "green chile", "serrano", "jalapeno", "thai chil", "bird", "hot green",
      "green hot", "fresh chil"), (), "green_chili"),
    (("red chil", "red chile", "kashmiri chil", "dried chil", "chile", "chilies", "chillies",
      "chilli", "chili pepper", "hot pepper", "cayenne"), ("chili sauce",), "@pantry"),
    (("coconut milk", "coconut cream", "creamed coconut"), (), "coconut_milk"),
    (("coconut",), ("coconut oil", "coconut water"), "coconut"),
    (("yogurt", "yoghurt", "curd", "dahi"), ("frozen yogurt",), "yogurt"),
    (("buttermilk",), (), "yogurt"),
    (("peanut butter",), (), "peanut_butter"),
    (("cashew",), (), "cashew"), (("almond",), ("almond milk",), "almond"),
    (("pistachio", "pista"), (), "pistachio"), (("walnut",), (), "walnut"),
    (("peanut",), (), "peanut"), (("raisin", "sultana"), (), "raisin"),
    (("chana dal", "channa dal", "bengal gram", "split chickpea", "yellow split pea",
      "split yellow pea"), (), "chana_dal"),
    (("moong", "mung"), (), "moong_dal"),
    (("urad", "black gram", "black lentil"), (), "urad_dal"),
    (("toor", "tuvar", "toovar", "arhar", "pigeon pea"), (), "toor_dal"),
    (("red lentil", "masoor"), (), "masoor_dal"),
    (("lentil", "dal", "dhal"), (), "lentil"),
    (("kidney bean", "rajma"), (), "rajma"),
    (("chickpea", "garbanzo", "chana", "chole"), ("chickpea flour",), "chickpea"),
    (("black-eyed", "black eyed"), (), "black_eyed_peas"),
    (("sweet potato", "yam"), (), "sweet_potato"),
    (("potato",), ("potato flour", "potato chip"), "potato"),
    (("spring onion", "green onion", "scallion", "chive"), (), "spring_onion"),
    (("onion", "shallot"), ("onion powder", "onion soup", "onion ring", "onion seed"), "onion"),
    (("tomato",), ("tomato ketchup", "sun-dried", "sundried"), "tomato"),
    (("garlic",), ("garlic powder", "garlic salt"), "garlic"),
    (("ginger",), ("ginger powder", "ground ginger", "ginger ale"), "ginger"),
    (("coriander", "cilantro", "dhania"), ("coriander powder", "coriander seed", "ground coriander"), "coriander"),
    (("mint",), (), "mint"), (("basil",), (), "basil"), (("parsley",), (), "parsley"),
    (("dill",), (), "dill"), (("methi", "fenugreek leaves"), (), "methi"),
    (("spinach", "palak"), (), "spinach"),
    (("mushroom",), (), "mushroom"),
    (("capsicum", "bell pepper", "sweet pepper", "green pepper", "red pepper", "yellow pepper"),
     ("red pepper flakes",), "capsicum"),
    (("cucumber",), (), "cucumber"), (("courgette", "zucchini"), (), "zucchini"),
    (("eggplant", "aubergine", "brinjal", "baingan"), (), "eggplant"),
    (("okra", "bhindi", "lady finger", "ladies finger"), (), "okra"),
    (("cauliflower", "gobi"), (), "cauliflower"), (("cabbage",), (), "cabbage"),
    (("carrot",), (), "carrot"), (("beetroot", "beet"), (), "beetroot"),
    (("pumpkin", "butternut", "squash"), (), "pumpkin"),
    (("bottle gourd", "lauki", "doodhi"), (), "bottle_gourd"),
    (("bitter gourd", "karela", "bitter melon"), (), "bitter_gourd"),
    (("peas",), ("chick", "black-eyed", "black eyed", "split", "pigeon"), "peas"),
    (("corn",), ("cornflour", "corn flour", "cornstarch", "corn starch", "corn syrup",
                  "popcorn", "corn oil", "cornmeal"), "corn"),
    (("green bean", "french bean", "string bean"), (), "beans"),
    (("lemon", "lime"), ("lemon grass", "lemongrass"), "lemon"),
    (("banana", "plantain"), (), "banana"), (("mango",), ("mango powder",), "mango"),
    (("apple",), ("pineapple", "apple cider vinegar"), "apple"),
    (("pineapple",), (), "pineapple"), (("orange",), (), "orange"),
    (("paneer", "panir", "cottage cheese"), (), "paneer"),
    (("cheese",), ("cheesecloth",), "cheese"),
    (("cream",), ("ice cream", "cream of", "cream cheese"), "cream"),
    (("condensed milk",), (), "condensed_milk"),
    (("milk",), ("coconut", "almond", "soy", "oat", "rice milk", "buttermilk"), "milk"),
    (("butter",), ("peanut butter", "butternut", "butter beans", "cashew butter"), "butter"),
    (("egg",), ("eggplant", "eggless", "egg noodle"), "egg"),
    (("chicken",), ("chicken stock", "chicken broth", "chicken bouillon"), "chicken"),
    (("lamb", "mutton", "goat"), (), "mutton"),
    (("prawn", "shrimp"), (), "prawn"),
    (("fish", "tuna", "salmon", "cod", "tilapia", "pomfret", "kingfish", "grouper",
      "catfish", "haddock", "mackerel", "sardine", "trout", "halibut", "snapper"),
     ("fish sauce",), "fish"),
    (("tofu",), (), "tofu"),
    (("rice",), ("rice flour", "rice noodle", "rice vinegar", "wild rice", "rice paper",
                 "rice wine", "rice milk"), "rice"),
    (("semolina", "sooji", "suji", "rava"), (), "semolina"),
    (("poha", "flattened rice", "beaten rice"), (), "poha"),
    (("besan", "gram flour", "chickpea flour"), (), "besan"),
    (("flour", "maida", "atta"), ("rice flour", "corn flour", "cornflour", "soya flour",
                                   "soy flour", "almond flour", "coconut flour"), "flour"),
    (("oats", "oatmeal"), (), "oats"),
    (("noodle", "maggi"), ("rice noodle",), "noodles"),
    (("pasta", "spaghetti", "penne", "macaroni", "fettuccine", "linguine", "fusilli"), (), "pasta"),
    (("bread", "naan", "pita", "roti", "chapati", "bun", "roll", "toast", "tortilla",
      "flatbread", "pav"), ("breadcrumb", "bread crumb"), "bread"),
    (("tamarind", "imli"), (), "tamarind"),
]

# Single clean words the trained model knows that are fine as fridge items even without
# a family rule (vegetables, fruit, grains). Anything else unrecognised is dropped.
CLEAN_EXTRA = {
    "celery", "lettuce", "quinoa", "turnip", "parsnip", "radish", "broccoli", "asparagus",
    "kale", "leek", "avocado", "pear", "grapes", "pomegranate", "papaya", "guava", "dates",
    "fig", "apricot", "strawberry", "blueberry", "millet", "barley", "couscous",
    "arugula", "watermelon", "melon", "plum", "peach", "kiwi", "olive", "olives",
    "sprouts", "beansprouts", "jackfruit", "drumstick", "artichoke",
}


# --- Helpers ----------------------------------------------------------------------


def _clean_phrase(raw: str) -> str:
    text = re.sub(r"\([^)]*\)", " ", str(raw).lower())
    text = text.replace("&", " and ")
    text = re.sub(r"[^a-z0-9%\- ]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _strip_qualifiers(text: str) -> str:
    words = [w for w in text.split() if w not in QUALIFIERS]
    return " ".join(words) if words else text


def _singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("oes") and len(word) > 4:
        return word[:-2]
    if word.endswith("ses") or word.endswith("xes") or word.endswith("ches"):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


class Canonicalizer:
    """Map a raw Food.com ingredient phrase onto (kind, token).

    ``kind`` is ``"pantry"`` (assumed on hand), ``"ingredient"`` (matched against the
    fridge) or ``"unknown"`` (the trained model has never seen it — dropped from matching
    but still counted, so recipes full of exotic items can be filtered out).
    """

    def __init__(self, vocab: set[str], aliases: dict[str, str]) -> None:
        self.vocab = vocab
        self.aliases = {k.lower(): v for k, v in aliases.items()}

    def __call__(self, raw: str) -> tuple[str, str]:
        text = _clean_phrase(raw)
        if not text:
            return "unknown", ""
        for candidate in (text, _strip_qualifiers(text)):
            if candidate in SPECIAL:
                return "ingredient", SPECIAL[candidate]
            if (candidate in PANTRY_WORDS or candidate == "oil"
                    or candidate.split()[-1] in _PANTRY_HEADS
                    or " ".join(candidate.split()[-2:]) in _PANTRY_HEADS):
                return "pantry", candidate.replace(" ", "_")
            if candidate in SPECIAL:
                return "ingredient", SPECIAL[candidate]
            if candidate in self.aliases:
                return "ingredient", self.aliases[candidate]
        core = _strip_qualifiers(text)
        words = core.split()
        singular = " ".join(words[:-1] + [_singular(words[-1])]) if words else core
        for candidate in (singular, core):
            if candidate in SPECIAL:
                return "ingredient", SPECIAL[candidate]
            if candidate in self.aliases:
                return "ingredient", self.aliases[candidate]
            if candidate in PANTRY_WORDS:
                return "pantry", candidate.replace(" ", "_")
        padded = f" {text} "
        for needles, exclusions, token in FAMILIES:
            if any(n in padded for n in needles) and not any(x in padded for x in exclusions):
                if token == "@pantry":
                    return "pantry", core.replace(" ", "_")
                return "ingredient", token
        for candidate in (_singular(core), core):
            if candidate in CLEAN_EXTRA or (candidate + "s") in CLEAN_EXTRA:
                return "ingredient", candidate.replace(" ", "_")
        return "unknown", core.replace(" ", "_")


def contains_groups(raw_ingredients: list[str]) -> list[str]:
    """Diet/allergen groups present anywhere in the raw ingredient text."""
    found: set[str] = set()
    for raw in raw_ingredients:
        text = " " + _clean_phrase(raw) + " "
        for group, needles in CONTAINS_RULES.items():
            if not any(n in text for n in needles):
                continue
            cleaned = text
            for neg in NOT_CONTAINS.get(group, ()):
                cleaned = cleaned.replace(neg, " ")
            if any(n in cleaned for n in needles):
                found.add(group)
        if "fish sauce" in text:
            found.add("fish")
    return sorted(found)


def _title(name: str) -> str:
    text = re.sub(r"\s+", " ", str(name)).strip()
    # The dump strips apostrophes: "amit s amazing curry" -> "amit's amazing curry".
    text = re.sub(r"\b([a-z]+) s\b", r"\1's", text)
    small = {"and", "with", "or", "of", "in", "a", "the", "on", "for", "to"}
    words = text.split(" ")
    out = [w if (i and w in small) else (w[:1].upper() + w[1:]) for i, w in enumerate(words)]
    return " ".join(out)


def _sentence(step: str) -> str:
    text = re.sub(r"\s+", " ", str(step)).strip()
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\(\s+", "(", text).replace(" )", ")")
    if not text:
        return ""
    text = text[0].upper() + text[1:]
    if text[-1] not in ".!?":
        text += "."
    return text


def _slug(title: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:48] or "recipe"
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}_{n}", n + 1
    taken.add(slug)
    return slug


def _estimate_minutes(n_steps: int, n_ingredients: int) -> int:
    return int(min(90, max(10, 5 * n_steps + 2 * n_ingredients)))


# --- Main build -----------------------------------------------------------------------


def build(vocab_path: str, n_indian: int, n_global: int, raw_path: str = _RAW) -> dict[str, Any]:
    import pandas as pd

    vocab = set(json.load(open(vocab_path, encoding="utf-8")))
    aliases = json.load(open(_ALIASES, encoding="utf-8")).get("aliases", {})
    canon = Canonicalizer(vocab, aliases)
    with open(_RECIPES, encoding="utf-8") as handle:
        data = json.load(handle)
    curated = [r for r in data["recipes"] if r.get("source", "frost") == "frost"]
    taken = {r["id"] for r in curated}
    curated_titles = {r["title"].lower() for r in curated}

    df = pd.read_csv(raw_path)
    rows: list[dict[str, Any]] = []
    for rec in df.itertuples(index=False):
        try:
            tags = ast.literal_eval(rec.tags)
            steps = ast.literal_eval(rec.steps)
            raw_ings = ast.literal_eval(rec.ingredients)
        except (ValueError, SyntaxError):
            continue
        indian = "indian" in tags or "pakistani" in tags
        region = next((t for t in GLOBAL_TAGS if t in tags), None)
        if not indian and region is None and not ({"breakfast", "salads"} & set(tags)):
            continue
        if not (3 <= len(steps) <= 18) or not (3 <= len(raw_ings) <= 18):
            continue
        title = _title(rec.name)
        if len(title) < 4 or len(title) > 60 or title.lower() in curated_titles:
            continue
        ingredients: list[str] = []
        pantry: list[str] = []
        unknown = 0
        for raw in raw_ings:
            kind, token = canon(raw)
            if kind == "pantry":
                if token not in pantry:
                    pantry.append(token)
            elif kind == "ingredient":
                if token not in ingredients:
                    ingredients.append(token)
            else:
                unknown += 1
        if not (2 <= len(ingredients) <= 10) or unknown > 1:
            continue
        contains = contains_groups(raw_ings)
        if any(g in contains for g in ("meat",)) and not any(
            t in ingredients for t in ("chicken", "mutton", "beef", "pork")
        ):
            # Meat dishes must expose the meat as a token so diet rules can see it.
            continue
        if {"beef", "pork"} & set(ingredients) or "bacon" in " ".join(raw_ings).lower():
            continue  # decided: no beef/pork dishes in an Indian-kitchen app
        diet = "non-veg" if any(g in contains for g in NON_VEG_GROUPS) else (
            "egg" if "egg" in contains else "veg")
        minutes = rec.minutes if isinstance(rec.minutes, (int, float)) else None
        time_estimated = not (minutes and 3 <= minutes <= 300)
        time_min = _estimate_minutes(len(steps), len(raw_ings)) if time_estimated else int(minutes)
        calories = float(rec.calories) if rec.calories == rec.calories else None
        if calories is not None and not (20 <= calories <= 1500):
            calories = None
        meal = sorted({MEAL_TAGS[t] for t in tags if t in MEAL_TAGS})
        out_tags = meal + (["non-veg"] if diet == "non-veg" else ["vegetarian"] if diet == "veg" else ["egg"])
        if "vegan" in tags and diet == "veg" and "dairy" not in contains and "honey" not in contains:
            out_tags.append("vegan")
        if time_min <= 20:
            out_tags.append("quick")
        known_share = sum(1 for t in ingredients if t in SPECIAL.values() or t in aliases.values())
        rows.append({
            "id": None,
            "title": title,
            "ingredients": ingredients,
            "pantry": pantry,
            "tags": sorted(set(out_tags)),
            "time_min": time_min,
            "time_estimated": time_estimated,
            "steps": [s for s in (_sentence(x) for x in steps) if s],
            "ingredient_lines": [re.sub(r"\s+", " ", str(x)).strip() for x in raw_ings],
            "diet": diet,
            "diet_estimated": True,
            "contains": contains,
            "calories": round(calories) if calories is not None else None,
            "calories_source": "food.com" if calories is not None else None,
            "cuisine_hint": "indian" if indian else region,
            "source": "food.com",
            "_rank": (known_share / len(ingredients), -unknown, -abs(len(steps) - 8)),
            "_indian": indian,
        })

    rows.sort(key=lambda r: r["_rank"], reverse=True)
    indian_rows = [r for r in rows if r["_indian"]][:n_indian]
    global_rows = [r for r in rows if not r["_indian"]][:n_global]
    imported = []
    seen_titles: set[str] = set()
    for row in indian_rows + global_rows:
        key = row["title"].lower()
        if key in seen_titles:
            continue
        seen_titles.add(key)
        row["id"] = _slug(row["title"], taken)
        row.pop("_rank")
        row.pop("_indian")
        imported.append(row)
    for r in curated:
        r.setdefault("source", "frost")
    data["recipes"] = curated + imported
    data["_comment"] = (
        "Recipe corpus. The first recipes (source 'frost') are hand-written; the rest "
        "(source 'food.com') are imported by training/import_recipes.py from the public "
        "Food.com recipe dataset. 'ingredients' are canonical tokens matched against the "
        "fridge; 'pantry' items (salt, oil, spices) are assumed on hand. 'contains' lists "
        "diet/allergen groups found in the raw ingredient text, used by the household rules. "
        "Fields ending in _estimated / _source say what was estimated rather than taken "
        "from the dataset."
    )
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--vocab", required=True)
    parser.add_argument("--indian", type=int, default=1000)
    parser.add_argument("--global", dest="n_global", type=int, default=250)
    parser.add_argument("--raw", default=_RAW)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    data = build(args.vocab, args.indian, args.n_global, args.raw)
    imported = [r for r in data["recipes"] if r.get("source") == "food.com"]
    indian = sum(1 for r in imported if r.get("cuisine_hint") == "indian")
    print(f"curated={len(data['recipes']) - len(imported)} imported={len(imported)} indian={indian}")
    if not args.dry_run:
        with open(_RECIPES, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
            handle.write("\n")


if __name__ == "__main__":
    main()
