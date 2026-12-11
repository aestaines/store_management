"""Categories, subcategories, units and brands used by the seed commands."""

CATEGORIES = [
    ("Rice & Grains", "RICE", ["White Rice", "Well-Milled Rice", "Sinandomeng Rice", "Dinorado Rice", "Jasmine Rice", "Brown Rice", "Glutinous Rice", "Corn Grits", "Oats"]),
    ("Cooking Essentials", "COOK", ["Cooking Oil", "Soy Sauce", "Vinegar", "Fish Sauce", "Salt", "Sugar", "Flour", "Cornstarch", "Seasonings", "Baking Ingredients"]),
    ("Canned & Packaged Goods", "CANN", ["Sardines", "Corned Beef", "Tuna", "Luncheon Meat", "Meatloaf", "Pork and Beans", "Canned Fruits", "Condensed Milk", "Evaporated Milk"]),
    ("Noodles & Pasta", "NOOD", ["Instant Noodles", "Cup Noodles", "Pancit Canton", "Spaghetti", "Macaroni", "Bihon", "Sotanghon"]),
    ("Snacks & Biscuits", "SNAK", ["Potato Chips", "Corn Chips", "Crackers", "Cookies", "Wafers", "Candies", "Chocolates", "Peanuts", "Popcorn"]),
    ("Beverages", "BEVE", ["Bottled Water", "Mineral Water", "Soft Drinks", "Fruit Juice", "Powdered Juice", "Coffee", "Tea", "Chocolate Drinks", "Energy Drinks"]),
    ("Fruits & Vegetables", "FRUV", ["Banana", "Apple", "Orange", "Mango", "Calamansi", "Tomato", "Onion", "Garlic", "Potato", "Carrots", "Cabbage", "Pechay", "Eggplant"]),
    ("Meat & Frozen Products", "MEAT", ["Chicken", "Pork", "Beef", "Hotdogs", "Longganisa", "Tocino", "Ham", "Bacon", "Burger Patties", "Meatballs", "Frozen Nuggets", "Frozen Fish"]),
    ("Dairy & Eggs", "DAIR", ["Fresh Milk", "Powdered Milk", "Cheese", "Butter", "Margarine", "Yogurt", "Chicken Eggs"]),
    ("Bakery & Bread", "BAKE", ["White Bread", "Wheat Bread", "Pandesal", "Spanish Bread", "Ensaymada", "Donuts", "Cakes", "Muffins"]),
    ("Household & Cleaning", "HOUS", ["Laundry Detergent", "Fabric Conditioner", "Dishwashing Liquid", "Bleach", "Floor Cleaner", "Toilet Cleaner", "Disinfectant", "Garbage Bags", "Sponges", "Cleaning Cloths"]),
    ("Personal Care & Hygiene", "PERS", ["Bath Soap", "Shampoo", "Conditioner", "Toothpaste", "Toothbrush", "Deodorant", "Facial Wash", "Lotion", "Tissue", "Sanitary Products", "Diapers"]),
    ("Baby Products", "BABY", ["Baby Diapers", "Baby Wipes", "Baby Powder", "Baby Shampoo", "Baby Soap", "Baby Lotion", "Baby Formula", "Baby Food"]),
    ("School & Office Supplies", "SCHL", ["Notebooks", "Ballpens", "Pencils", "Erasers", "Bond Paper", "Folders", "Envelopes", "Markers", "Scissors", "Staplers", "Glue"]),
    ("Hardware & Electrical", "HARD", ["Batteries", "Light Bulbs", "Extension Cords", "Electrical Tape", "Screws", "Nails", "Padlocks", "Adhesives", "Flashlights"]),
    ("Pet Supplies", "PETS", ["Dog Food", "Cat Food", "Pet Treats", "Cat Litter", "Pet Shampoo", "Pet Accessories"]),
]

UNITS = [
    ("Piece", "pcs", False), ("Pack", "pack", False), ("Box", "box", False), ("Case", "case", False),
    ("Bottle", "btl", False), ("Can", "can", False), ("Kilogram", "kg", True), ("Gram", "g", True),
    ("Liter", "L", True), ("Milliliter", "mL", True), ("Meter", "m", True), ("Dozen", "doz", False),
    ("Bundle", "bundle", False), ("Sack", "sack", False),
]

# 1 <from> = <factor> <to>; general rules that hold for every product.
GENERAL_CONVERSIONS = [("kg", "g", 1000), ("L", "mL", 1000), ("doz", "pcs", 12)]

BRANDS = [
    "Lucky Me!", "Nissin", "Payless", "Datu Puti", "Silver Swan", "Mama Sita's", "UFC", "Del Monte", "Century Tuna",
    "Argentina", "Purefoods", "CDO", "Ligo", "555", "Alaska", "Bear Brand", "Nestle", "Milo", "Nescafe", "Kopiko",
    "Great Taste", "Coca-Cola", "Pepsi", "Royal", "Sprite", "C2", "Tang", "Zesto", "Piattos", "Nova", "Oishi",
    "Jack 'n Jill", "Rebisco", "SkyFlakes", "Fita", "Hansel", "Magic Flakes", "Cloud 9", "Tide", "Surf", "Ariel",
    "Downy", "Joy", "Zonrox", "Domex", "Lysol", "Safeguard", "Dove", "Palmolive", "Head & Shoulders", "Colgate",
    "Close Up", "Rexona", "Pond's", "Kleenex", "Modess", "Pampers", "EQ", "Huggies", "Johnson's", "Cerelac", "Enfagrow",
    "HBW", "Panda", "Faber-Castell", "Mongol", "Pentel", "Eveready", "Energizer", "Philips", "Omni", "Pedigree", "Whiskas",
    "Magnolia", "Selecta", "Gardenia", "Tasty Boy", "Bear Brand Adult", "Lactum", "Dutch Mill", "Knorr", "Maggi", "Ajinomoto", "Marca Leon",
    "Wilcon", "Baguio Fresh", "Local Farm",
]
