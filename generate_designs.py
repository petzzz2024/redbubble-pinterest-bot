#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Redbubble bot v3 - PTICE (shop "Feathered Gossip" - Birds with opinions.)

Isti tok kao bot za životinje, prepravljen za birding nišu:
  1. Bira 5 vrsta ptica iz SPISKA SA TAČNIM ŠARAMA (BIRDS niže), bez ponavljanja dok se spisak ne potroši.
     Mešavina: britanske/evropske ptice iz dvorišta (rupa na tržištu) + severnoameričke ptice iz dvorišta (najveće
     tržište) + omiljene ptice birdera (sove, vrane, čaplje, puffin...). Sezonske ptice dobijaju prednost (Božić -> crvendać...).
     Google autosuggest rangira kandidate po stvarnoj potražnji.
  2. Za svaku pticu 5 dizajna:
     - idiom (2):     poznat engleski idiom o pticama nacrtan DOSLOVNO (night owl, winging it, a little bird told me...)
                      + relatable humor (introverti, umor, kafa, anksioznost, socijalna baterija) - formula tvog bestselera
     - birder (2):    šala koju razumeju samo birderi (lifer, life list, dipped, dawn chorus, binoculars, bird app...)
     - character (1): ptica sa karakterom ("Birds with opinions"), kratka rečenica u oblačiću ili bez teksta
  3. Slika: Fal.ai Z-Image Turbo u stilu brenda (slatka punačka ptica, debela tamnoplava kontura, ravne boje,
     TAČNE šare vrste) -> Gemini vision proverava tekst I šare vrste -> pozadina se skida PO BOJI (boja pozadine se
     bira po bojama ptice: magenta / plava / zelena) -> 8000x8000 transparentan PNG bez obruba.
  4. Izlaz: folder po ptici sa <ptica>_podaci.txt (Naslov / Opis / Tagovi / Slika / Tip / Koncept)
     + zajednički podaci_<datum>.txt; sve na Telegram.

Opcije (environment promenljive, sve su opcione):
  BIRDS_PER_RUN=5   DESIGNS_PER_BIRD=5   IDIOMS_PER_BIRD=2   BIRDER_PER_BIRD=2   IMAGE_ATTEMPTS=3   TARGET_SIZE=8000
  MIN_DESIGNS_PER_BIRD=2 -> ptica se šalje ako ima bar toliko koncepata/slika (1 = šalje se i jedna jedina slika)
  IMAGE_ENGINE=muse      -> (podrazumevano) Muse Image 2, 4 dizajna jedne ptice na jednoj slici, 6 ptica po pokretanju;
                            IMAGE_ENGINE=zturbo vraća stari način (Z-Image Turbo, 5 ptica x 5 dizajna, tekst u lenti)
  MAGNIFIC_API_KEY       -> Muse se prvo traži preko Magnific-a; ako ga Magnific API ne prihvati, ide preko Fal-a
  USE_MAGNIFIC=0         -> odmah preko Fal-a     UPSCALER=recraft|seedvr|none
  SHEET_ATTEMPTS=1       -> dizajn koji ne prođe proveru se izbacuje (2 = nova slika samo za odbačene)
  KEEP_FLAGGED=1         -> pošalji i slike koje ni posle svih pokušaja ne prođu proveru (podrazumevano se ne šalju)
  (stara imena ANIMALS_PER_RUN / DESIGNS_PER_ANIMAL i dalje rade)
  STICKER_BORDER=1       -> doda beli obrub nalepnice oko dizajna (podrazumevano isključeno)
  METADATA_ONLY=1        -> samo koncepti/naslovi/tagovi, bez slika i Telegrama (jeftin test)
  VERIFY_IMAGE_TEXT=0    -> isključi proveru teksta i šara na slici
  USE_AUTOSUGGEST=0      -> isključi Google autosuggest
  USED_FILE / HISTORY_FILE -> imena fajlova sa istorijom (podrazumevano used_birds.txt i design_history_birds.json)
"""
import os
import re
import sys
import json
import time
import random
import zipfile
import difflib
import datetime
import unicodedata
from io import BytesIO

import requests
from PIL import Image, ImageFilter, ImageChops, ImageDraw
try:
    import numpy as np          # dolazi uz onnxruntime/rembg iz requirements.txt
except ImportError:             # bez numpy-ja bot radi kao ranije (samo BiRefNet)
    np = None
from google import genai
from google.genai import types

# ---------------------------------------------------------------------------
# KONFIGURACIJA
# ---------------------------------------------------------------------------
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
FAL_KEY = os.getenv("FAL_KEY")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")


def env_int(name, default):
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


IMAGE_ATTEMPTS = max(1, env_int("IMAGE_ATTEMPTS", 3))
# Slika koja ni posle svih pokušaja ne prođe proveru (greška u tekstu, ruke, pogrešna vrsta) se NE šalje.
# KEEP_FLAGGED=1 -> ipak je pošalji, sa oznakom "!!! PROVERI SLIKU" u txt fajlu (kao ranije).
KEEP_FLAGGED = os.getenv("KEEP_FLAGGED", "0") == "1"
TARGET_SIZE = env_int("TARGET_SIZE", 8000)
VERIFY_IMAGE_TEXT = os.getenv("VERIFY_IMAGE_TEXT", "1") != "0"
METADATA_ONLY = os.getenv("METADATA_ONLY", "0") == "1"
USE_SEARCH_GROUNDING = os.getenv("USE_SEARCH_GROUNDING", "1") != "0"
USE_AUTOSUGGEST = os.getenv("USE_AUTOSUGGEST", "1") != "0"

STICKER_BORDER = os.getenv("STICKER_BORDER", "0") == "1"      # beli obrub nalepnice: isključen; uključi sa STICKER_BORDER=1
# Muse Image 2: prvo preko Magnific-a (tvoj MAGNIFIC_API_KEY), a ako ga Magnific API ne prihvati, preko Fal-a ($0.01/slika)
MAGNIFIC_API_KEY = os.getenv("MAGNIFIC_API_KEY")
MAGNIFIC_MODEL = os.getenv("MAGNIFIC_MODEL", "muse-image-2")
USE_MAGNIFIC = os.getenv("USE_MAGNIFIC", "1") != "0"
FAL_MUSE_ENDPOINT = os.getenv("FAL_MUSE_ENDPOINT", "meta/muse-image-2")
UPSCALER = os.getenv("UPSCALER", "recraft").strip().lower()    # recraft (0,4 centa) | seedvr (~1,3 centa, oštriji) | none
# Dizajn koji ne prođe proveru se samo izbacuje (bez nove slike, bez dodatnog troška). SHEET_ATTEMPTS=2 bi za
# odbačene dizajne pravio još jednu sliku.
SHEET_ATTEMPTS = max(1, env_int("SHEET_ATTEMPTS", 1))

# Posebni fajlovi za ptice, da se ne mešaju sa botom za životinje (used_animals.txt / design_history.json)
USED_FILE = os.getenv("USED_FILE", "used_birds.txt")
HISTORY_FILE = os.getenv("HISTORY_FILE", "design_history_birds.json")
BLOCKED_FILE = "blocked_terms.txt"      # opciono: dodatni zaštićeni pojmovi, jedan po liniji
OUTPUT_DIR = "output_images"

# Ograničenja polja na Redbubble-u (prema vodičima trećih strana; proveri u svom nalogu)
TITLE_MAX = 70                # tvoj bestseler ima 67 znakova, pa Redbubble prima i duže od 60
DESC_MAX = 500
TAGS_COUNT = 15
TAG_MAX_LEN = 30
MAX_ANIMAL_TAGS = 7          # najviše toliko tagova sme da sadrži samo ime životinje (ostalo: kupac, prilika, tema, stil)

# Gemini modeli po redu (stanje Gemini API-ja 19.12.2026). Bot uzima prvi koji radi; ako model ne postoji, nema ga na
# tvom nalogu ili mu je potrošena dnevna kvota, prelazi na sledeći. Redosled možeš promeniti bez diranja koda:
# GEMINI_MODELS=gemini-helium,gemini-3.8-flash,...
#   gemini-helium         najnoviji (18.12.2026), Google-ov podrazumevani model, ima besplatni nivo
#   gemini-4-hydrogen     prethodnik Helium-a, i dalje aktivan, ima besplatni nivo
#   gemini-3.8-flash      ima besplatni nivo; plaćena cena se duplira od 1.1.2027.
#   gemini-3.5-flash-lite najjeftiniji aktuelni model, ima besplatni nivo
#   ostali                stariji rezervni modeli
AVAILABLE_MODELS = [m.strip() for m in os.getenv("GEMINI_MODELS", "").split(",") if m.strip()] or [
    'gemini-helium',
    'gemini-4-hydrogen',
    'gemini-3.8-flash',
    'gemini-3.5-flash-lite',
    'gemini-3.6-flash',
    'gemini-3.1-flash-lite',
    'gemini-3.5-flash',
]

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

# ---------------------------------------------------------------------------
# REČNICI I PRAVILA
# ---------------------------------------------------------------------------
# Cele reči (ne podstringovi: 'are' je u starom kodu odbijao 'hare'). Hvata i "razgovor" modela umesto imena životinje.
BANNED_ANIMAL_WORDS = {
    'forbidden', 'wait', 'waiting', 'none', 'nema', 'zabranjeno', 'animal', 'animals', 'unknown', 'here', 'are',
    'trending', 'example', 'species', 'na', 'null', 'other', 'various', 'result', 'results', 'list', 'note',
    'sure', 'okay', 'ok', 'sorry', 'cannot', 'can', 'will', 'please', 'following', 'below', 'above', 'based',
    'search', 'for', 'the', 'and', 'is', 'sources', 'source', 'json', 'array', 'item', 'items', 'name', 'type',
}

# Zaštićeni nazivi: ovo je mera opreza, a ne pravni savet. Dopuni preko blocked_terms.txt.
BLOCKED_TERMS = [
    # filmovi, crtani, igre
    "disney", "pixar", "marvel", "dc comics", "batman", "superman", "spiderman", "spider-man", "avengers",
    "star wars", "yoda", "baby yoda", "grogu", "mandalorian", "harry potter", "hogwarts", "pokemon", "pokémon",
    "pikachu", "nintendo", "mario", "zelda", "sonic the hedgehog", "sanrio", "hello kitty", "kuromi",
    "cinnamoroll", "my melody", "pusheen", "snoopy", "charlie brown", "garfield", "bluey", "peppa pig",
    "paw patrol", "minion", "minions", "mickey", "minnie", "winnie the pooh", "pooh", "tigger", "eeyore",
    "lion king", "simba", "nemo", "bambi", "dumbo", "totoro", "ghibli", "studio ghibli", "naruto",
    "dragon ball", "spongebob", "nickelodeon", "cartoon network", "looney tunes", "bugs bunny",
    "tom and jerry", "scooby doo", "sesame street", "muppets", "kung fu panda", "madagascar", "zootopia",
    "stranger things", "game of thrones", "squid game", "baby shark", "cocomelon", "wednesday addams",
    "fortnite", "minecraft", "roblox", "among us", "angry birds", "lego", "barbie", "hot wheels",
    # igračke i trend-brendovi koji se pojavljuju u pretragama
    "needoh", "nee doh", "nee-doh", "squishmallow", "squishmallows", "labubu", "stanley cup",
    # memovi i poznate životinje (prava na lik)
    "grumpy cat", "nyan cat", "keyboard cat", "doge", "cheems", "harambe", "moo deng",
    # brendovi
    "nike", "adidas", "gucci", "louis vuitton", "chanel", "the north face", "under armour", "starbucks",
    "coca cola", "coca-cola", "pepsi", "mcdonalds", "mcdonald's", "netflix", "hbo", "tesla",
    # sport i muzika
    "nfl", "nba", "mlb", "nhl", "fifa", "taylor swift", "beyonce", "blackpink", "bts",
    # PTICE: crtani likovi, maskote i logotipi
    "tweety", "woody woodpecker", "road runner", "roadrunner", "big bird", "daffy", "donald duck", "daisy duck",
    "duolingo", "duo the owl", "twitter", "hedwig", "zazu", "iago", "flappy bird", "pingu", "happy feet",
    "foghorn leghorn", "heckle and jeckle", "scrooge mcduck", "toucan sam", "froot loops", "red bull",
    # PTICE: sportski timovi sa imenom ptice (množina = tim; Redbubble ih privremeno suspenduje radi provere brenda)
    "blue jays", "cardinals", "orioles", "ravens", "eagles", "falcons", "seahawks", "penguins", "pelicans",
    "red wings", "blackhawks", "hawks", "ducks fan", "thunderbirds", "fighting irish",
    # PTICE: birding brendovi, aplikacije i organizacije
    "ebird", "merlin bird id", "merlin app", "audubon", "rspb", "cornell lab", "sibley", "birds aren't real",
    "birds arent real", "angry bird", "reddit",
]

# Pretrage koje nisu kupovne namere za majice/stikere (ne koristimo ih kao tagove)
NON_MERCH_WORDS = {
    "stocking", "stockings", "ornament", "ornaments", "decoy", "decoys",
    "svg", "png", "pdf", "clipart", "clip", "wallpaper", "wallpapers", "coloring", "colouring", "drawing",
    "tattoo", "cake", "pattern", "crochet", "knitting", "amigurumi", "plush", "plushie", "stuffed", "toy",
    "toys", "free", "amazon", "etsy", "walmart", "target", "ebay", "near", "price", "prices", "for sale",
    "adopt", "adoption", "buy", "diy", "template", "templates", "vector", "emoji", "font", "keyboard",
    "recipe", "recipes", "facts", "habitat", "diet", "lifespan", "pet", "vet", "care",
    "video", "videos", "song", "movie", "game", "games", "app", "download", "stock", "photo", "photos",
    "image", "images", "picture", "pictures", "pics", "gif", "sound", "sounds", "noise", "noises",
    # druga značenja iste reči (iz pravog izlaza: poodle skirt, turkey tail mushroom, reindeer moss, turkey trot...)
    "meaning", "names", "name", "skirt", "skirts", "mushroom", "mushrooms", "shuttle", "trot", "vulture",
    "moss", "cuts",
    # PTICE: pretrage koje nisu kupovina majice/nalepnice (hrana, kućice, zvuk, informacije, sport)
    "feeder", "feeders", "seed", "seeds", "suet", "cage", "cages", "nest", "nests", "egg", "eggs", "box", "boxes",
    "birdhouse", "birdhouses", "bath", "call", "calls", "chirp", "identification", "identify", "id", "migration",
    "map", "range", "symbolism", "spiritual", "dream", "tattoos", "hood", "jersey", "team", "logo", "mascot",
    "football", "baseball", "hockey", "basketball", "church", "pope",
    "basket", "baskets", "documentary", "documentaries", "census", "kit", "kits",
}

# Fraza iz autosuggest-a se koristi samo ako je ostatak (posle imena životinje) SAMO ove reči: kupac/prilika/proizvod.
# Time otpadaju nevezane pretrage ("turkey run state park", "poodle skirt", "reindeer needoh").
_INTENT_RAW = """
gift gifts idea ideas for him her his hers men man women woman kid kids boy boys girl girls adult adults teen teens
mom moms mother mothers dad dads father fathers mama papa mommy daddy grandma grandpa grandmother grandfather aunt
uncle sister brother wife husband girlfriend boyfriend friend friends teacher teachers nurse nurses coworker
coworkers boss lover lovers love fan fans funny cute adorable kawaii shirt shirts tshirt t tee tees sticker stickers
hoodie hoodies mug mugs christmas birthday halloween thanksgiving valentine valentines easter anniversary graduation
holiday holidays present presents themed theme style aesthetic vibe vibes quote quotes saying sayings humor joke
jokes pun puns and with the a an of to in on s clothing apparel outfit outfits decor owner owners parent parents
people person lady ladies stuff things dog dogs cat cats puppy puppies kitten kittens bird birds animal animals
wildlife farm secret santa stocking stuffer stuffers party college student students work office day baby babies
adhd anxiety anxious introvert introverted extrovert mental health chaos chaotic meme memes sarcastic sarcasm coffee
caffeine monday mondays tired sleepy lazy nap naps grumpy angry overthinker overthinking procrastination procrastinator
neurodivergent social battery awkward weird unhinged aesthetic neon retro vintage kawaii cartoon sticker stickers laptop
water bottle humor humour relatable saying sayings idiom quote quotes mood vibe club squad crew
birding birdwatching birdwatcher birdwatchers birder birders watcher watchers watching watch nerd nerds geek geeks
ornithology ornithologist backyard garden british uk european england scottish irish american north nature wildlife
outdoor outdoors hiking hiker spotting spotter twitcher twitchers lifer life list binoculars bins early night owl
morning person dawn chorus winter spring autumn retirement retired retiree grandparent lady guy
"""

GENERIC_TAGS = {
    "art", "design", "cool", "new", "awesome", "trending", "best", "sale", "nice", "great", "good", "amazing",
    "popular", "redbubble", "trend", "viral", "hot", "top", "unique", "original", "artwork", "illustration",
    "graphic", "graphics", "image", "picture", "gift", "gifts", "present", "shirt", "tshirt", "t-shirt",
}

# Nazivi proizvoda ne idu u tagove: Redbubble ih sam dodaje po proizvodu, a kod tebe troše mesto za prave pretrage
PRODUCT_WORDS = {
    "sticker", "stickers", "decal", "decals", "shirt", "shirts", "tshirt", "tshirts", "t-shirt", "t-shirts", "tee", "tees",
    "hoodie", "hoodies", "sweatshirt", "sweatshirts", "mug", "mugs", "poster", "posters", "tote", "apparel", "merch",
    "leggings",
}

PRODUCT_RE = re.compile(r"(?i)\b(" + "|".join(sorted((re.escape(w) for w in PRODUCT_WORDS), key=len, reverse=True))
                        + r"|stick it|stick on|wear it|laptop|water bottle|planner|tumbler)\b")

TITLE_BANNED_RE = re.compile(
    r"(?i)\b(stickers?|designs?|t-?shirts?|tshirts?|shirts?|hoodies?|posters?|redbubble)\b")
# "Gift" ne ide u naslov: naslov opisuje dizajn, a poklon-pretrage pokrivaju tagovi i opis.
# Briše se cela fraza ("Gift Idea", "Gift For Dad", "Gifts For Birders"), da ne ostane "Funny Birding For Dad".
TITLE_GIFT_RE = re.compile(
    r"(?i)\b(perfect |great |ideal |unique |cute |funny )?(gifts?|presents?)( ideas?)?"
    r"( for (him|her|them|men|women|dad|mom|mum|grandpa|grandma|kids|friends?|birders?|bird lovers?|bird watchers?|"
    r"birdwatchers?|nature lovers?|[a-z-]+ lovers?|[a-z-]+ fans?))?\b")

# Druga značenja reči iz pravog izlaza (poodle skirt, turkey tail mushroom, reindeer moss, turkey trot, llama vs alpaca...)
TITLE_OFFTOPIC_RE = re.compile(r"(?i)\b(skirts?|mushrooms?|shuttle|trot|vultures?|moss|meaning|state park|vs\.?|versus)\b")

CLAIM_RE = re.compile(
    r"(?i)(free shipping|best[- ]?sell|limited (time|edition)|guarantee|\d+\s?% off|\bsale\b|\$\s?\d|"
    r"\bdiscount|premium quality|high[- ]quality|100% cotton|ships? (in|within)|fast delivery|"
    r"order now|buy now|click)")

ANIMAL_COLOR_WORDS = {
    "red", "black", "blue", "white", "green", "grey", "gray", "brown", "little", "giant", "common", "great",
    "lesser", "greater", "golden", "yellow", "orange", "pink", "purple", "spotted", "striped", "american",
    "african", "asian", "european", "arctic", "wild", "baby", "mini", "miniature", "toy",
    # PTICE: pridevi u imenu vrste (glavna reč je ona posle njih: "barn owl" -> "owl", "house sparrow" -> "sparrow")
    "northern", "eastern", "western", "eurasian", "atlantic", "house", "barn", "rock", "mourning", "downy", "pileated",
    "tufted", "snowy", "bald", "horned", "carrion", "pied", "coal", "long", "tailed", "ruby", "throated", "winged",
    "capped", "dark", "eyed", "cedar", "tawny", "headed",
}

# ---------------------------------------------------------------------------
# PTICE: spisak vrsta sa TAČNIM šarama (birderi primete svaku grešku)
# region: uk = Britanija/Evropa (rupa na tržištu), na = Severna Amerika (najveće tržište), both/world = svuda
# palette: samo boje bitne za pozadinu koja se skida: "pink" (i ljubičasta), "blue", "green"
# marks: šare koje generator MORA da nacrta (ulaze u prompt slike i u proveru slike)
# seasons: sezone u kojima ptica dobija prednost (id-jevi iz SEASONS)
# ---------------------------------------------------------------------------
def _b(region, palette, marks, seasons=()):
    return {"region": region, "palette": set(palette), "marks": marks, "seasons": list(seasons)}


BIRDS = {
    # --- Britanija / Evropa ---
    "european robin": _b("uk", [], "olive-brown crown, back, wings and tail; bright orange-red face and breast edged with a "
                         "thin blue-grey border; off-white belly; big black eye; thin dark bill; slim brown legs", ["christmas"]),
    "blue tit": _b("uk", ["blue", "green"], "bright blue cap, wings and tail; white cheeks; thin dark navy line through the "
                   "eye; dark navy collar line around the cheek and a small dark bib; lemon-yellow belly; yellow-green back; "
                   "one white wing bar; tiny dark bill"),
    "great tit": _b("uk", ["blue", "green"], "glossy black head and neck with big white cheek patches; yellow belly with a "
                    "bold black stripe down the middle of the breast; olive-green back; blue-grey wings with one white wing "
                    "bar; small dark bill"),
    "long-tailed tit": _b("uk", ["pink"], "tiny round fluffy body with a very long thin black-and-white tail; white head with "
                          "a broad black stripe above each eye; black back; dusky-pink shoulders and flanks; whitish breast; "
                          "tiny stubby black bill", ["christmas"]),
    "coal tit": _b("uk", [], "small bird with a black cap and black bib; white cheeks; white patch on the back of the neck; "
                   "grey back; buff-white belly; two white wing bars; tiny dark bill"),
    "european goldfinch": _b("uk", [], "bright red face mask; white cheeks and throat; black crown and nape; warm buff-brown "
                             "back and flanks; black wings with a broad bright yellow wing bar; black tail with white spots; "
                             "pale pointed bill", ["spring-easter"]),
    "bullfinch": _b("uk", ["pink", "blue"], "chunky male with a glossy black cap and chin; rosy-pink cheeks and breast; "
                    "blue-grey back; black wings with one pale grey-white wing bar; white rump; black tail; short thick black "
                    "bill", ["christmas"]),
    "chaffinch": _b("uk", ["pink", "blue"], "male with a blue-grey cap and nape; rusty-pink face and breast; chestnut-brown "
                    "back; olive rump; black wings with two bold white wing bars; white outer tail feathers; grey bill"),
    "house sparrow": _b("both", [], "male with a grey crown; chestnut-brown stripe behind the eye and on the nape; black bib; "
                        "pale grey cheeks and belly; brown back streaked with black; one white wing bar; short thick dark bill"),
    "common starling": _b("both", ["pink", "green"], "glossy black body with an oily green-and-purple sheen and small white "
                          "star-like spots; pointed yellow bill; reddish legs"),
    "common blackbird": _b("uk", [], "male entirely glossy black; bright orange-yellow bill and yellow eye-ring; dark legs; "
                           "fairly long tail"),
    "wren": _b("uk", [], "tiny round warm-brown bird; fine dark barring on the wings and tail; short tail cocked straight up; "
               "pale cream eyebrow stripe; paler buff belly; thin slightly curved bill"),
    "magpie": _b("uk", ["blue", "green"], "black head, breast and back; bright white belly and white shoulder patches; very "
                 "long black tail with a blue-green gloss; black wings with a blue sheen; strong black bill"),
    "eurasian jay": _b("uk", ["pink", "blue"], "pinkish-brown body; pale crown streaked with black; bold black moustache "
                       "stripe; white throat; bright blue-and-black barred patch on the wing; black wings and tail; white "
                       "rump; pale eye"),
    "common kingfisher": _b("uk", ["blue", "green"], "electric blue-turquoise back, crown and wings; bright orange cheeks and "
                            "belly; white throat and a white patch on the side of the neck; long dagger-shaped black bill; "
                            "tiny bright red legs"),
    "goldcrest": _b("uk", ["green"], "tiny round olive-green bird; bright yellow crown stripe bordered with black; plain pale "
                    "face with a big black eye; two white wing bars; very thin dark bill", ["christmas"]),
    "eurasian nuthatch": _b("uk", ["blue"], "blue-grey back and crown; long black stripe through the eye; white cheeks and "
                            "throat; warm orange-buff belly; chestnut flanks; strong pointed dark bill; short tail"),
    "great spotted woodpecker": _b("uk", [], "black-and-white pied pattern; large white oval shoulder patches; white cheeks "
                                   "crossed by black lines; bright red patch under the tail; small red patch on the back of "
                                   "the head; strong chisel bill"),
    "tawny owl": _b("uk", [], "round head with no ear tufts; mottled rusty-brown body with darker streaks; pale facial disc "
                    "outlined in brown; big dark eyes", ["halloween"]),
    "grey heron": _b("uk", [], "tall grey wader; white head and neck; black stripe from the eye to long black head plumes; "
                     "black streaks down the front of the neck; long yellow-orange dagger bill; grey back; long yellowish legs"),
    "pied wagtail": _b("uk", [], "slim black-and-white bird; black crown, back and bib; white face and belly; white wing bars; "
                       "long black tail with white edges; thin black bill"),
    "jackdaw": _b("uk", [], "small black crow; soft grey nape and sides of the head; pale silvery-white eye; short black bill",
                  ["halloween"]),
    # --- Severna Amerika ---
    "american robin": _b("na", [], "dark grey-brown back; brick-orange breast; blackish head with broken white eye-ring; "
                         "yellow bill; white patch under the tail", ["spring-easter"]),
    "northern cardinal": _b("na", [], "male bright red all over; tall pointed red crest; black face mask around a thick "
                            "orange-red cone-shaped bill", ["christmas"]),
    "blue jay": _b("na", ["blue"], "bright blue crest, back, wings and tail; black necklace collar; white face and pale "
                   "grey-white belly; wings and tail barred with black and white; black bill"),
    "black-capped chickadee": _b("na", [], "black cap and black bib; bright white cheeks; soft grey back; white belly with "
                                 "warm buff flanks; tiny black bill", ["christmas"]),
    "american goldfinch": _b("na", [], "male bright lemon-yellow body; black forehead cap; black wings with white wing bars; "
                             "black-and-white tail; small orange cone-shaped bill", ["spring-easter", "summer"]),
    "eastern bluebird": _b("na", ["blue"], "bright royal-blue head, back, wings and tail; rusty-orange throat and breast; "
                           "white belly; small dark bill", ["spring-easter"]),
    "ruby-throated hummingbird": _b("na", ["green"], "tiny bird with a glossy green back and crown; glowing ruby-red throat; "
                                    "white collar and pale belly; long needle-thin black bill", ["summer"]),
    "downy woodpecker": _b("na", [], "small black-and-white woodpecker; white stripe down the back; black wings with white "
                           "spots; black-and-white striped face; small red patch on the back of the head; short chisel bill"),
    "tufted titmouse": _b("na", [], "soft grey upperparts; pointed grey crest; small black patch above the bill; big black "
                          "eyes; white belly; rusty-orange flanks"),
    "dark-eyed junco": _b("na", [], "slate-grey head, back and breast; clean white belly; pale ivory bill; white outer tail "
                          "feathers; dark eyes", ["christmas"]),
    "mourning dove": _b("na", [], "soft buff-brown dove with a small round head; black spots on the wings; long pointed tail "
                        "with white tips; dark eye; reddish legs"),
    "red-winged blackbird": _b("na", [], "male glossy black all over; bright red shoulder patches edged with a yellow "
                               "stripe; pointed black bill", ["spring-easter"]),
    "great blue heron": _b("na", ["blue"], "tall blue-grey wader; white face with a black stripe above the eye ending in "
                           "black plumes; long yellow dagger bill; rusty thighs; long legs"),
    "great horned owl": _b("na", [], "large owl with tall ear tufts; mottled grey-brown body with fine bars; orange facial "
                           "disc; bright yellow eyes; white throat patch", ["halloween"]),
    "bald eagle": _b("na", [], "dark brown body and wings; bright white head and tail; big hooked yellow bill; yellow feet; "
                     "pale yellow eyes"),
    "pileated woodpecker": _b("na", [], "large black woodpecker; flaming red crest; white stripes down the face and neck; "
                              "long chisel bill; red moustache stripe"),
    "cedar waxwing": _b("na", [], "sleek soft brown-grey bird with a smooth crest; black mask edged in white; pale yellow "
                        "belly; bright yellow tail tip; small waxy red tips on the wings"),
    "northern mockingbird": _b("na", [], "slim grey bird; long dark tail with white outer feathers; white wing patches; pale "
                               "grey belly; thin dark bill; pale yellow eye"),
    "house finch": _b("na", [], "male with a bright red head, throat and breast; brown streaked back, wings and belly; short "
                      "thick grey bill"),
    # --- Svuda / omiljene ptice birdera ---
    "atlantic puffin": _b("world", ["blue"], "black back, crown and collar; white cheeks and belly; large triangular bill "
                          "striped red-orange, yellow and blue-grey; dark eye with a red eye-ring; bright orange feet"),
    "barn owl": _b("world", [], "heart-shaped white face; small black eyes; golden-buff and soft grey upperparts with tiny dark "
                   "spots; white underparts; long legs", ["halloween"]),
    "snowy owl": _b("world", [], "big white owl with black-brown spots and bars; round head; bright yellow eyes; feathered "
                    "feet", ["christmas"]),
    "crow": _b("world", [], "all glossy black body; heavy black bill; black legs; dark eye", ["halloween"]),
    "common raven": _b("world", [], "large all-black bird; shaggy throat feathers; massive black bill; wedge-shaped tail",
                       ["halloween"]),
    "rock pigeon": _b("world", ["pink", "green"], "soft grey body; iridescent green-and-violet neck; two black bars on each "
                      "wing; orange eye; red feet"),
    "barn swallow": _b("world", ["blue"], "glossy dark blue back and wings; brick-red forehead and throat; cream to rusty "
                       "belly; very long forked tail streamers; tiny bill", ["summer"]),
    "mallard": _b("world", ["green", "blue"], "male with a glossy green head; thin white neck ring; chestnut-brown breast; "
                  "pale grey body; yellow bill; orange feet; curled black tail feathers; blue wing patch edged with white"),
    "shoebill": _b("world", [], "huge slate-grey stork-like bird; giant shoe-shaped pale bill with a hooked tip; pale yellow "
                   "eyes; serious stare; long legs"),
    "flamingo": _b("world", ["pink"], "bright pink body; long thin neck and legs; bent pink bill with a black tip; black "
                   "flight feathers", ["summer"]),
    # --- Britanija / Evropa (dodato) ---
    "european greenfinch": _b("uk", ["green"], "olive-green body; bright yellow flashes on the wings and the sides of the "
                              "tail; grey patch on the wings; stout pale pinkish bill; slightly forked tail"),
    "eurasian siskin": _b("uk", ["green"], "small yellow-green finch; male with a black cap and a small black chin; bright "
                          "yellow face and breast; streaked flanks; black wings with broad yellow wing bars; thin pointed bill"),
    "yellowhammer": _b("uk", [], "male with a bright canary-yellow head and underparts; brown back streaked with chestnut and "
                       "black; rusty-brown rump; faint dark lines on the face; long tail with white outer feathers; small "
                       "grey bill"),
    "song thrush": _b("uk", [], "warm brown back, wings and tail; creamy-white breast covered in neat dark arrow-shaped "
                      "spots; buff wash on the breast; thin dark bill; pinkish legs"),
    "dunnock": _b("uk", ["blue"], "blue-grey head and breast; warm brown back streaked with black; brown wings; thin fine dark "
                  "bill; reddish-brown eye; pinkish legs"),
    "wood pigeon": _b("uk", ["pink", "blue"], "plump blue-grey pigeon; white patch on the side of the neck with a "
                      "green-and-purple sheen; pinkish-mauve breast; white band across each wing; orange bill with a "
                      "yellow tip; pale yellow eye; pink legs"),
    "collared dove": _b("uk", ["pink"], "pale sandy-grey dove with a soft pinkish-buff wash; thin black half-collar on the "
                        "back of the neck edged with white; dark red eye; dark wingtips; long tail with white corners"),
    "green woodpecker": _b("uk", ["green"], "bright green back and wings; yellow rump; bright red crown; black mask around a "
                           "pale eye; red-centred black moustache stripe; pale greenish-grey underparts; long strong bill"),
    "little owl": _b("uk", [], "small round owl with no ear tufts; brown back covered in white spots; pale belly streaked "
                     "with brown; flat-topped head with pale eyebrows giving a frowning look; bright yellow eyes",
                     ["halloween"]),
    "eurasian eagle-owl": _b("uk", [], "huge owl with long ear tufts; tawny-brown body streaked with dark brown; bright "
                             "orange eyes; pale throat; feathered feet", ["halloween"]),
    "common kestrel": _b("uk", ["blue"], "small falcon; male with a blue-grey head and tail; chestnut-brown back with small "
                         "black spots; buff breast with dark spots; black band at the tail tip; thin dark moustache stripe; "
                         "yellow eye-ring and feet; small hooked bill"),
    "red kite": _b("uk", [], "rusty-red body; long deeply forked rusty tail; pale grey-white streaked head; dark wingtips with "
                   "white patches under the wings; hooked bill with a yellow base; yellow feet"),
    "eurasian hoopoe": _b("uk", ["pink"], "warm pinkish-orange body; tall orange fan-shaped crest tipped with black; bold "
                          "black-and-white striped wings and tail; long thin down-curved bill"),
    "european bee-eater": _b("uk", ["blue", "green"], "chestnut crown and back; golden-yellow shoulders; yellow throat edged "
                             "with a thin black necklace; black mask; turquoise-blue belly; green tail with two pointed "
                             "central feathers; long thin curved black bill", ["summer"]),
    "mute swan": _b("uk", [], "large all-white swan; long S-shaped neck; bright orange bill with a black knob at the base; "
                    "black legs and feet"),
    "white stork": _b("uk", [], "tall white bird with black flight feathers on the wings; long straight bright red bill; "
                      "long red legs", ["spring-easter"]),
    "oystercatcher": _b("uk", [], "bold black-and-white wader; black head, breast and back; white belly; long straight bright "
                        "orange-red bill; red eye-ring; pink legs"),
    "northern lapwing": _b("uk", ["green", "pink"], "black-and-white plover with a long thin wispy black crest; dark glossy "
                           "green back with a purple sheen; black breast band; white face and belly; orange patch under "
                           "the tail; pinkish legs"),
    "bohemian waxwing": _b("uk", ["pink"], "plump soft pinkish-brown bird with a big swept-back crest; black mask and black "
                           "chin; bright yellow tip to the tail; wings marked with yellow, white and small waxy red tips; "
                           "rusty patch under the tail", ["christmas"]),
    "firecrest": _b("uk", ["green"], "tiny round olive-green bird; bold white eyebrow stripe above a black eye-stripe; bright "
                    "orange-and-yellow crown stripe bordered with black; bronze patch on the shoulders; white wing bars; "
                    "thin dark bill"),
    "treecreeper": _b("uk", [], "small mouse-like bird; mottled brown back streaked with buff; clean silvery-white belly; "
                      "white eyebrow; long thin down-curved bill; stiff long tail"),
    "crested tit": _b("uk", [], "small bird with a pointed black-and-white speckled crest; white face with a black curved "
                      "line around the cheek; black bib; warm brown back; buff-white belly"),
    "grey wagtail": _b("uk", ["blue"], "slim bird with a blue-grey back; bright lemon-yellow underparts and rump; male with a "
                       "black throat; white eyebrow; very long black tail with white edges; pinkish legs"),
    "golden oriole": _b("uk", [], "male bright golden-yellow body; black wings; black tail with yellow corners; pinkish-red "
                        "bill; small black line between the eye and the bill", ["summer"]),
    "herring gull": _b("both", [], "white head and body; pale silver-grey back; black wingtips with white spots; yellow bill "
                       "with a red spot near the tip; pale yellow eye; pink legs", ["summer"]),
    # --- Severna Amerika (dodato) ---
    "northern flicker": _b("na", [], "warm brown back barred with black; pale buff belly covered with round black spots; "
                           "black crescent bib; grey cap with a red patch on the back of the head; black moustache stripe; "
                           "bright yellow under the wings and tail"),
    "red-bellied woodpecker": _b("na", [], "black-and-white zebra-barred back; bright red cap from the bill to the back of "
                                 "the neck; pale buff-grey face and belly; faint reddish wash on the belly; long chisel bill"),
    "carolina wren": _b("na", [], "small round warm cinnamon-brown wren; bold white eyebrow stripe; buff-orange belly; white "
                        "throat; barred wings and tail; tail cocked up; long slightly curved bill"),
    "white-breasted nuthatch": _b("na", ["blue"], "blue-grey back; black cap; clean white face and breast; rusty patch under "
                                  "the tail; long straight pointed bill; short tail"),
    "red-breasted nuthatch": _b("na", ["blue"], "small nuthatch with a blue-grey back; black cap; bold white eyebrow above a "
                                "black eye-stripe; rusty-orange breast; short tail; straight pointed bill"),
    "baltimore oriole": _b("na", [], "male bright flame-orange body; black head, back and wings; white wing bar; orange-and-"
                           "black tail; pointed silver-grey bill", ["spring-easter"]),
    "scarlet tanager": _b("na", [], "male brilliant scarlet-red body; jet-black wings and tail; pale thick bill", ["summer"]),
    "indigo bunting": _b("na", ["blue"], "male entirely deep electric indigo-blue; darker blue-black wings and tail; small "
                         "conical silver-grey bill", ["summer"]),
    "rose-breasted grosbeak": _b("na", [], "male black head, back and wings; bright rose-red triangle on a white breast; white "
                                 "belly; white wing patches; big pale conical bill", ["spring-easter"]),
    "evening grosbeak": _b("na", ["green"], "male dull golden-yellow body; dark brown head with a bright yellow eyebrow; black "
                           "wings with big white patches; black tail; huge pale greenish-yellow conical bill", ["christmas"]),
    "song sparrow": _b("na", [], "brown streaky sparrow; white breast heavily streaked with brown and a dark central spot; "
                       "grey face with brown stripes; rusty-brown wings; long rounded tail"),
    "white-throated sparrow": _b("na", [], "crown with bold black-and-white stripes; bright white throat; small yellow spot "
                                 "between the eye and the bill; plain grey breast; rusty-brown streaked back"),
    "steller's jay": _b("na", ["blue"], "dark charcoal-black head and tall shaggy crest; deep blue body, wings and tail; fine "
                        "black bars on the wings and tail; small pale blue streaks on the forehead"),
    "gray catbird": _b("na", [], "slim smooth slate-grey bird; neat black cap; long black tail; rusty-chestnut patch under "
                       "the tail; dark eye; thin black bill"),
    "belted kingfisher": _b("na", ["blue"], "big-headed blue-grey kingfisher with a shaggy crest; white collar and white "
                            "belly; blue-grey breast band; large dagger-like black bill"),
    "canada goose": _b("na", [], "black head and long black neck; white chinstrap patch across the cheeks; brown-grey body; "
                       "pale breast; white patch under the tail; black bill and legs"),
    "common loon": _b("na", [], "black head; red eye; black dagger bill; black-and-white striped necklace on the neck; black "
                      "back checkered with white spots; white belly"),
    "wild turkey": _b("na", ["blue"], "big dark bronze-brown body with a shiny sheen; bare blue-and-red head; red wattle "
                      "hanging from the throat; fanned tail with rusty tips; bristly beard on the chest; long pink legs",
                      ["thanksgiving"]),
    "red-tailed hawk": _b("na", [], "brown back; pale chest with a band of dark streaks across the belly; rusty-red tail; dark "
                          "brown head; hooked bill; yellow feet"),
    "american kestrel": _b("na", ["blue"], "small colourful falcon; rusty-orange back barred with black; blue-grey wings; two "
                           "black vertical stripes on a white face; rusty tail with a black band; spotted buff breast"),
    "osprey": _b("na", [], "dark brown back and wings; clean white belly and head; broad dark brown stripe through the yellow "
                 "eye; hooked black bill; pale grey feet"),
    "barred owl": _b("na", [], "round head with no ear tufts; grey-brown body; dark brown bars across the upper chest and "
                     "streaks down the belly; big dark brown eyes; pale yellow bill", ["halloween"]),
    "eastern screech owl": _b("na", [], "tiny owl with small pointed ear tufts; grey bark-like plumage with dark streaks; "
                              "bright yellow eyes; pale bill", ["halloween"]),
    "burrowing owl": _b("na", [], "small long-legged owl with a round head and no ear tufts; brown body spotted with white; "
                        "white eyebrows and chin; bright yellow eyes; long bare grey legs"),
    "greater roadrunner": _b("na", ["blue"], "long-legged streaky brown-and-white ground bird; shaggy dark crest; very long "
                             "tail; bare blue-and-orange skin behind the eye; long strong bill"),
    "anna's hummingbird": _b("na", ["green", "pink"], "tiny bird with a green back; glowing magenta-pink crown and throat; "
                             "grey belly; long thin black bill"),
    "killdeer": _b("na", [], "brown back; white belly; two black bands across a white breast; white forehead and eyebrow; "
                   "red eye-ring; bright orange rump; long tail", ["spring-easter"]),
    "chipping sparrow": _b("na", [], "rusty-red cap; white eyebrow above a black eye-line; plain grey breast; streaked brown "
                           "back; small dark bill"),
    "sandhill crane": _b("na", [], "tall grey crane; bright red forehead cap; white cheeks; long dark legs; straight dark "
                         "bill"),
    # --- Svuda / omiljene (dodato) ---
    "emperor penguin": _b("world", [], "upright penguin with a black head, back and flippers; white belly; bright "
                          "yellow-orange ear patches fading to pale yellow on the upper breast; long slightly curved black "
                          "bill with an orange stripe", ["christmas"]),
    "gentoo penguin": _b("world", [], "black head with a white band across the top like a headband; bright orange-red bill; "
                         "orange feet; black back and flippers; white belly", ["christmas"]),
    "keel-billed toucan": _b("world", ["green", "blue"], "black body; bright yellow face and chest; huge bill in lime-green, "
                             "orange and blue with a dark red tip; red patch under the tail; blue feet"),
    "scarlet macaw": _b("world", ["blue"], "bright scarlet-red body; wings with yellow and blue feathers; long red-and-blue "
                        "tail; bare white face; big hooked pale-and-black bill"),
    "cockatiel": _b("world", [], "soft grey body; tall yellow crest; yellow face with round bright orange cheek patches; white "
                    "wing patches; dark eye"),
    "budgerigar": _b("world", ["green", "blue"], "bright lime-green body; yellow face and forehead; fine black wavy bars on "
                     "the back of the head and wings; small black throat spots; dark blue cheek patch; long blue-green "
                     "tail"),
    "sulphur-crested cockatoo": _b("world", [], "big all-white parrot; tall bright yellow crest; pale yellow wash under the "
                                   "wings; dark grey curved bill; dark eye; grey feet"),
    "laughing kookaburra": _b("world", ["blue"], "big-headed kingfisher; off-white head and belly; dark brown stripe through "
                              "the eye; brown back and wings with pale blue spots on the shoulder; rusty tail barred with "
                              "black; huge dark bill"),
    "brown kiwi": _b("world", [], "round brown bird with shaggy hair-like feathers; no visible wings or tail; very long thin "
                     "slightly curved pale bill; short strong legs"),
    "ostrich": _b("world", [], "huge flightless bird; black body feathers with white wing plumes and a white tail; long bare "
                  "pinkish-grey neck and legs; small head with big eyes and long lashes; flat broad bill"),
    "peacock": _b("world", ["blue", "green"], "male peafowl: glossy royal-blue neck and breast; fan-shaped crest; long green "
                  "train covered in big eye spots; white stripes around the eye"),
    "secretary bird": _b("world", [], "tall long-legged bird of prey; pale grey body; long black quill-like crest feathers at "
                         "the back of the head; bare orange-red face; black thighs; long tail"),
    "african grey parrot": _b("world", [], "soft grey body with a scaled pattern; bright red tail; pale white face around a "
                              "pale yellow eye; black curved bill"),
    "great egret": _b("world", [], "tall all-white heron; long S-shaped neck; long yellow bill; black legs and feet"),
    "superb fairywren": _b("world", ["blue"], "male bright sky-blue crown, cheeks and back; black stripe through the eye and "
                           "black collar; dark blue throat; grey-brown wings; long cocked blue tail"),
    "galah": _b("world", ["pink"], "rosy-pink face, neck and breast; pale pink crest; soft grey back, wings and tail; pale "
                "bill"),
}

REGION_TAGS = {
    "uk": ["british birds", "garden birds", "uk birds", "birdwatching"],
    "na": ["backyard birds", "north american birds", "birdwatching"],
    "both": ["backyard birds", "garden birds", "birdwatching"],
    "world": ["birdwatching", "bird lover", "wildlife"],
}

# Boja pozadine koja se skida: bira se tako da je NEMA na ptici (roze ptica na magenti bi nestala).
# (id, opis za prompt, negativne boje, regex boja koje se brišu iz scene, zamena)
CHROMAS = [
    ("magenta", "PURE SOLID HOT MAGENTA (#FF00FF) CHROMA KEY BACKGROUND", "magenta, hot pink, pink, fuchsia, purple,",
     re.compile(r"(?i)\b(neon |hot |bright |pastel |light )?(magenta|pink|fuchsia|purple|violet|lilac|lavender)\b"), "red"),
    ("blue", "PURE SOLID NEON BLUE (#0044FF) CHROMA KEY BACKGROUND", "blue, neon blue, cyan, teal, turquoise,",
     re.compile(r"(?i)\b(neon |bright |electric |royal |sky |light |pale )?(blue|cyan|teal|turquoise|azure)\b"), "orange"),
    ("green", "PURE SOLID NEON GREEN (#00FF00) CHROMA KEY BACKGROUND", "green, neon green, lime, chartreuse,",
     re.compile(r"(?i)\b(neon |bright |lime |light |pale |leafy )?(green|lime|chartreuse|mint)\b"), "orange"),
]
_CHROMA_FAMILY = {"magenta": "pink", "blue": "blue", "green": "green"}


def bird_info(bird):
    return BIRDS.get(bird, _b("world", [], f"the real natural colors and markings of a {bird}"))


RED_MARKS_RE = re.compile(r"(?i)\b(red|scarlet|crimson|vermilion|rosy|rose|ruby|purple)\b")


def chroma_for(bird):
    """Prva pozadina čije boje nema na ptici: magenta -> plava -> zelena.
    Crvene ptice (kardinal, češljugar, house finch...) NE idu na magentu: crvena je preblizu, pa je skidanje pozadine
    jelo vrh krune i ostavljalo ljubičast obod. Za njih prvo zelena (najdalja od crvene), pa plava."""
    info = bird_info(bird)
    palette = info["palette"]
    order = CHROMAS
    if RED_MARKS_RE.search(info["marks"]):
        order = [CHROMAS[2], CHROMAS[1], CHROMAS[0]]
    for c in order:
        if _CHROMA_FAMILY[c[0]] not in palette:
            return c
    return CHROMAS[0]

# ---------------------------------------------------------------------------
# UGLOVI (kome je dizajn namenjen) I SEZONE
# Svaki dizajn iste životinje dobija drugi ugao -> drugačija pretraga, drugačiji kupac, bez kanibalizacije.
# ---------------------------------------------------------------------------
# (id, opis, početak (mesec, dan), kraj). Objavljuj 6-10 nedelja ranije jer indeksiranje traje.
SEASONS = [
    ("halloween", "Halloween (spooky-cute: pumpkins, bats, witch hats)", (8, 15), (10, 5)),
    ("thanksgiving", "Thanksgiving / autumn (pumpkin pie, leaves, gratitude)", (9, 10), (10, 20)),
    ("christmas", "Christmas / winter holidays (santa hats, cozy sweaters, candy canes, wrapped gifts)", (9, 15), (12, 5)),
    ("valentines", "Valentine's Day (hearts, love, friendship, anti-valentine humor)", (12, 15), (1, 25)),
    ("spring-easter", "Spring / Easter (flowers, bunny ears, eggs)", (2, 10), (3, 25)),
    ("mothers-day", "Mother's Day (gift for mom, flowers, hugs)", (3, 15), (4, 25)),
    ("fathers-day", "Father's Day (gift for dad, grill, fishing, dad jokes)", (4, 25), (5, 31)),
    ("summer", "Summer / vacation (sunglasses, ice cream, beach)", (3, 25), (5, 31)),
    ("back-to-school", "Back to school (backpacks, books, pencils)", (6, 10), (7, 25)),
]

SEASON_TAGS = {
    "halloween": ["halloween", "halloween gift", "spooky season", "autumn"],
    "thanksgiving": ["thanksgiving", "fall", "autumn", "grateful"],
    "christmas": ["christmas gift", "holiday gift", "christmas", "stocking stuffer", "winter"],
    "valentines": ["valentines day gift", "valentines day", "love", "galentines"],
    "spring-easter": ["easter gift", "spring", "easter"],
    "mothers-day": ["mothers day gift", "gift for mom", "mothers day"],
    "fathers-day": ["fathers day gift", "gift for dad", "fathers day"],
    "summer": ["summer", "vacation", "beach"],
    "back-to-school": ["back to school", "student gift", "teacher gift"],
}

ANIMAL_TAG_TEMPLATES = ["{a} lover", "funny {a}", "cute {a}", "{a} gift idea", "{a} bird", "{a} lovers gift"]
PADDING_TAGS = [
    "birding", "birdwatching", "bird watcher", "birder gift", "bird lover", "bird lover gift", "funny bird",
    "cute bird", "birding humor", "bird nerd", "ornithology", "nature lover", "wildlife", "backyard birds",
    "gift for birders", "birthday gift", "gift for her", "gift for him", "funny gift",
]


# ---------------------------------------------------------------------------
# POMOĆNE FUNKCIJE
# ---------------------------------------------------------------------------
def redact(text):
    """Skida tajne iz poruka o grešci (requests ume da ubaci Telegram token u URL u poruci)."""
    text = str(text)
    for secret in (GEMINI_API_KEY, FAL_KEY, TELEGRAM_BOT_TOKEN):
        if secret:
            text = text.replace(secret, "***")
    return text


def safe_name(text, limit=80):
    """Ime fajla/foldera kao u starom botu: obične reči sa razmacima ("Pug Pizza Lover.png"), bez brojeva i donjih crta."""
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().replace("'", "")
    text = re.sub(r"[^A-Za-z0-9 \-]", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -")
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] if " " in text[:limit] else text[:limit]
    return text.strip(" -") or "design"


def unique_name(folder_path, base, ext, taken):
    """Ako dva dizajna dobiju isto ime, drugi postaje 'Ime 2.png' (ne prepisuje prvi)."""
    name, n = f"{base}{ext}", 2
    while name.lower() in taken or os.path.exists(os.path.join(folder_path, name)):
        name = f"{base} {n}{ext}"
        n += 1
    taken.add(name.lower())
    return name


def singular(w):
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and re.search(r"(sses|shes|ches|xes|zes)$", w):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def tokens(text):
    return [singular(w) for w in re.findall(r"[a-z0-9]+", str(text).lower())]


def phrase_key(text):
    """'cute capybara' == 'capybaras cute': ključ za otkrivanje duplikata."""
    return " ".join(sorted(tokens(text)))


def mentions_animal(text, animal):
    core = set(tokens(animal)) - ANIMAL_COLOR_WORDS or set(tokens(animal))
    return bool(core & set(tokens(text)))


def canon(text):
    return re.sub(r"[^A-Z0-9]", "", str(text).upper())


def in_window(today, start, end):
    s = datetime.date(today.year, start[0], start[1])
    e = datetime.date(today.year, end[0], end[1])
    if s <= e:
        return s <= today <= e
    return today >= s or today <= e


def active_seasons(today):
    return [{"id": sid, "brief": brief} for sid, brief, s, e in SEASONS if in_window(today, s, e)]


def load_blocked_terms():
    terms = list(BLOCKED_TERMS)
    if os.path.exists(BLOCKED_FILE):
        try:
            with open(BLOCKED_FILE, "r", encoding="utf-8") as f:
                terms += [l.strip().lower() for l in f if l.strip() and not l.startswith("#")]
        except OSError:
            pass
    terms = sorted(set(t.lower() for t in terms), key=len, reverse=True)
    return re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(t) for t in terms) + r")(?![a-z0-9])", re.I)


BLOCKED_RE = load_blocked_terms()
INTENT_WORDS = {singular(w) for w in _INTENT_RAW.split()}     # isti oblik (jednina) kao tokens(): "christmas" -> "christma" na obe strane


def find_blocked(text):
    return sorted({m.group(1).lower() for m in BLOCKED_RE.finditer(str(text))})


ACRONYMS = {"lbb": "LBB", "lbbs": "LBBs", "foy": "FOY", "adhd": "ADHD", "uk": "UK", "usa": "USA", "omg": "OMG",
            "asap": "ASAP", "id": "ID", "diy": "DIY", "bto": "BTO", "ok": "OK"}
_ACRO_RE = re.compile(r"\b(" + "|".join(ACRONYMS) + r")\b", re.I)


def fix_acronyms(text):
    """'Just Another Lbb' -> 'Just Another LBB' (ali "id" samo kad nije deo običnog teksta malim slovima)."""
    return _ACRO_RE.sub(lambda m: ACRONYMS[m.group(1).lower()] if (m.group(1).lower() != "id" or m.group(1) != "id")
                        else m.group(1), str(text))


def smart_title(text):
    return fix_acronyms(" ".join(w[:1].upper() + w[1:] if w.islower() else w for w in text.split()))


def extract_json(text):
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", str(text).strip(), flags=re.I).strip()
    try:
        return json.loads(t)
    except ValueError:
        pass
    for opener, closer in (("[", "]"), ("{", "}")):
        s, e = t.find(opener), t.rfind(closer)
        if s != -1 and e > s:
            try:
                return json.loads(t[s:e + 1])
            except ValueError:
                continue
    raise ValueError("Nema validnog JSON-a u odgovoru")


# ---------------------------------------------------------------------------
# HTTP SA PONAVLJANJEM (stari kod nije imao timeout ni retry)
# ---------------------------------------------------------------------------
RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


def http_request(method, url, retries=3, backoff=4, timeout=120, **kwargs):
    last = "nepoznato"
    for attempt in range(1, retries + 1):
        try:
            r = requests.request(method, url, timeout=timeout, **kwargs)
            if r.status_code == 200:
                return r
            last = f"HTTP {r.status_code}: {redact(r.text)[:200]}"
            if r.status_code not in RETRY_STATUS:
                break
        except requests.exceptions.RequestException as e:
            last = redact(e)
        if attempt < retries:
            time.sleep(backoff * attempt)
    raise RuntimeError(f"{method} {redact(url)[:80]} nije uspeo: {last}")


# ---------------------------------------------------------------------------
# GEMINI
# ---------------------------------------------------------------------------
_client = None


def get_client():
    global _client
    if _client is None:
        if not GEMINI_API_KEY:
            raise RuntimeError("Nedostaje GEMINI_API_KEY u GitHub Secrets!")
        try:   # rok od 90 s po pozivu: preopterećen model ne sme da drži bota minutima
            _client = genai.Client(api_key=GEMINI_API_KEY, http_options=types.HttpOptions(timeout=90_000))
        except Exception:
            _client = genai.Client(api_key=GEMINI_API_KEY)
    return _client


# Stanje modela tokom JEDNOG pokretanja: model sa potrošenom kvotom (429) se više ne pokušava,
# a preopterećen model (503, prekinuta veza, istek roka) se pauzira 2 minuta. Ranije je SVAKI poziv prvo
# udarao u isti potrošen model i tek onda išao dalje, i tu je odlazila većina vremena.
_MODEL_DEAD = set()
_MODEL_PAUSED = {}


def _model_failed(model, err):
    msg = str(err)
    low = msg.lower()
    if any(k in low for k in ("not found", "not_found", "404", "is not supported", "permission_denied", "403",
                              "limit: 0", "not available")):
        if model not in _MODEL_DEAD:
            print(f"    [!] {model}: model ne postoji ili nije dostupan na tvom nalogu -> sledeći model")
        _MODEL_DEAD.add(model)
    elif "429" in msg or "RESOURCE_EXHAUSTED" in msg or "quota" in low:
        if "perday" in low.replace(" ", "") or "per day" in low or "daily" in low:
            if model not in _MODEL_DEAD:
                print(f"    [!] {model}: dnevna kvota potrošena -> preskačem ga do kraja pokretanja")
            _MODEL_DEAD.add(model)
        else:                                   # ograničenje po minutu: model se samo kratko pauzira
            m = re.search(r"retry(?:Delay| in)[^0-9]{0,12}(\d+(?:\.\d+)?)\s*s", msg)
            wait = min(120, float(m.group(1)) + 2) if m else 65
            _MODEL_PAUSED[model] = time.time() + wait
            print(f"    [!] {model}: previše zahteva u minuti -> pauza {wait:.0f} s, u međuvremenu sledeći model")
    elif any(s in msg for s in ("503", "UNAVAILABLE", "high demand", "disconnected", "timed out", "Timeout", "timeout",
                                "500", "INTERNAL")):
        _MODEL_PAUSED[model] = time.time() + 120


def _models_now():
    alive = [m for m in AVAILABLE_MODELS if m not in _MODEL_DEAD]
    ready = [m for m in alive if _MODEL_PAUSED.get(m, 0) <= time.time()]
    # ako su svi živi modeli pauzirani, probaj ih ipak (prvo onaj kome pauza najranije ističe)
    return ready or sorted(alive, key=lambda m: _MODEL_PAUSED.get(m, 0))


def gemini(prompt, json_mode=False, grounded=False, image=None, validator=None, label="gemini"):
    """Prolazi kroz modele dok jedan ne vrati odgovor koji prođe validator (preskače potrošene i preopterećene)."""
    client = get_client()
    contents = prompt
    if image is not None:
        data, mime = image
        contents = [types.Part.from_bytes(data=data, mime_type=mime), prompt]

    cfg = {}
    if grounded:
        cfg["tools"] = [types.Tool(google_search=types.GoogleSearch())]
    elif json_mode:
        cfg["response_mime_type"] = "application/json"
    config = types.GenerateContentConfig(**cfg) if cfg else None

    last_err = None
    models = _models_now()
    if not models:
        raise RuntimeError(f"Svim Gemini modelima je potrošena kvota ({label}). Pokreni bota ponovo sutra ili uključi naplatu.")
    for model in models:
        try:
            kwargs = {"model": model, "contents": contents}
            if config is not None:
                kwargs["config"] = config
            resp = client.models.generate_content(**kwargs)
            text = (getattr(resp, "text", None) or "").strip()
            if not text:
                raise ValueError("prazan odgovor")
            if validator is not None and not validator(text):
                raise ValueError("odgovor ne prolazi proveru oblika")
            return text
        except Exception as e:
            last_err = e
            _model_failed(model, e)
            if model not in _MODEL_DEAD and _MODEL_PAUSED.get(model, 0) <= time.time():
                print(f"    [!] {label}: model {model} nije uspeo ({redact(e)[:120]}). Sledeći...")
            time.sleep(1)
    raise RuntimeError(f"Svi Gemini modeli su otkazali ({label}): {redact(last_err)[:200]}")


# ---------------------------------------------------------------------------
# TRAJNO ČUVANJE (snima se posle SVAKE životinje, ne tek na kraju)
# ---------------------------------------------------------------------------
def load_used_animals(filename=USED_FILE):
    if os.path.exists(filename):
        with open(filename, "r", encoding="utf-8") as f:
            return [line.strip().lower() for line in f if line.strip()]
    return []


def save_used_animals(animals, filename=USED_FILE):
    with open(filename, "w", encoding="utf-8") as f:
        for animal in sorted(set(animals)):
            if animal:
                f.write(f"{animal}\n")


def load_history():
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("animals", {})
                data.setdefault("failed", {})
                return data
    except (OSError, ValueError):
        pass
    return {"animals": {}, "failed": {}}


def save_history(history):
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------------------
# 1) IZBOR ŽIVOTINJA
# ---------------------------------------------------------------------------
def valid_animal(name):
    name = re.sub(r"[^a-z\s-]", " ", str(name).lower())
    name = re.sub(r"\s+", " ", name).strip(" -")
    if not (2 <= len(name) <= 30) or len(name.split()) > 3 or any(len(w) < 2 for w in name.split()):
        return None
    if set(name.split()) & BANNED_ANIMAL_WORDS:      # cele reči (stari kod: 'are' je odbijao 'hare')
        return None
    if find_blocked(name):
        return None
    return " ".join(singular(w) for w in name.split())      # "red pandas" -> "red panda" (isti folder i ista provera ponavljanja)


def parse_animal_candidates(text):
    data = extract_json(text)
    if isinstance(data, dict):
        for key in ("animals", "candidates", "items", "results"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
    if not isinstance(data, list):
        raise ValueError("očekivan je JSON niz")
    out = []
    for item in data:
        if isinstance(item, str):
            out.append({"animal": item, "reason": "", "kind": ""})
        elif isinstance(item, dict):
            name = item.get("animal") or item.get("name")
            if name:
                out.append({"animal": str(name), "reason": str(item.get("reason", "")), "kind": str(item.get("kind", ""))})
    return out


def google_suggest(query):
    """Google autosuggest: stvarni upiti koje ljudi ukucavaju. Vraća [] ako je nedostupan."""
    try:
        r = requests.request("GET", "https://suggestqueries.google.com/complete/search",
                             params={"client": "firefox", "hl": "en", "gl": "us", "q": query},
                             headers={"User-Agent": UA}, timeout=8)
        if r.status_code != 200:
            return []
        data = r.json()
        return [s for s in data[1] if isinstance(s, str)] if isinstance(data, list) and len(data) > 1 else []
    except Exception:
        return []


def demand_score(animal):
    if not USE_AUTOSUGGEST:
        return None
    total = 0
    for seed in ("gift", "t shirt", "sticker"):
        total += len(google_suggest(f"{animal} {seed}"))
        time.sleep(0.3)
    return total


REPEAT_AFTER_DAYS = env_int("REPEAT_AFTER_DAYS", 30)


def bird_last_used(history):
    last = {}
    for d in history.get("designs", []):
        a, dt = d.get("animal"), d.get("date")
        if a and dt and (a not in last or dt > last[a]):
            last[a] = dt
    return last


def pick_animals(used, history, today, count):
    """Bira PTICE iz spiska BIRDS (samo vrste sa proverenim šarama):
    - bez ponavljanja dok se spisak ne potroši (onda novi krug; istorija naslova i fraza ostaje, pa dizajni nisu isti)
    - mešavina regiona: Britanija/Evropa, Severna Amerika, ostalo (sove, vrane, puffin...)
    - sezonske ptice imaju prednost (npr. crvendać i kardinal pred Božić)
    - Google autosuggest rangira kandidate po stvarnoj potražnji."""
    failed = history.get("failed", {})
    last = bird_last_used(history)
    used_keys = {phrase_key(a) for a in used} | {phrase_key(a) for a in last}
    ok = [b for b in BIRDS if failed.get(b, 0) < 3]
    fresh = [b for b in ok if phrase_key(b) not in used_keys]
    print(f"  -> Novih ptica (nikad rađenih) na spisku: {len(fresh)} od {len(BIRDS)}")
    season_ids = {s["id"] for s in active_seasons(today)}

    def age(b):
        dt = last.get(b)
        try:
            return (today - datetime.date.fromisoformat(dt)).days if dt else 10 ** 6
        except ValueError:
            return 10 ** 6

    if len(fresh) < count:
        # STARA GREŠKA: kad je ostalo manje novih ptica od count, ceo spisak se resetovao, preostale nove su
        # preskakane, a sezonske (crvendać, kardinal...) su odmah ponovo dolazile. Sad: sve nove prvo, a dopuna su
        # ptice rađene pre najmanje REPEAT_AFTER_DAYS dana, najstarije prve.
        old = sorted([b for b in ok if b not in fresh and age(b) >= REPEAT_AFTER_DAYS], key=lambda b: -age(b))
        need = count - len(fresh)
        if old:
            print(f"  -> Dopuna: {min(need, len(old))} ptica rađenih pre {REPEAT_AFTER_DAYS}+ dana (najstarije prve)")
        else:
            print(f"  -> ⚠ Nema dovoljno ptica: sve ostale su rađene u poslednjih {REPEAT_AFTER_DAYS} dana. "
                  f"Dodaj nove ptice u BIRDS ili smanji REPEAT_AFTER_DAYS.")
        random.shuffle(fresh)
        fresh.sort(key=lambda b: 0 if set(BIRDS[b]["seasons"]) & season_ids else 1)
        chosen = fresh + old[:need]
        if not chosen:                      # bolje najstarije ptice nego dan bez dizajna
            chosen = sorted(ok, key=lambda b: -age(b))[:count]
            print("  -> ⚠ Uzimam najstarije ptice uprkos pauzi, da dan ne prođe bez dizajna.")
        for b in chosen:
            print(f"     • {b} [{BIRDS[b]['region']}]{'' if b in fresh else f' [ponovo, posle {age(b)} dana]'}")
        return chosen
    pool = fresh

    def seasonal(b):
        return bool(set(BIRDS[b]["seasons"]) & season_ids)

    def bucket(b):
        r = BIRDS[b]["region"]
        return r if r in ("uk", "na") else "other"

    random.shuffle(pool)
    pool.sort(key=lambda b: 0 if seasonal(b) else 1)          # stabilno: sezonske napred, ostalo nasumično
    want = {"uk": max(1, round(count * 0.4)), "na": max(1, round(count * 0.4))}
    want["other"] = max(0, count - want["uk"] - want["na"])

    lists = {}
    for bk in ("uk", "na", "other"):
        cands = [b for b in pool if bucket(b) == bk][:max(2 * want[bk], want[bk])]
        if USE_AUTOSUGGEST and cands:
            print(f"  -> Procenjujem potražnju ({bk}) preko Google autosuggest-a...")
            scores = {b: (demand_score(b) or 0) + (5 if seasonal(b) else 0) for b in cands}
            cands.sort(key=lambda b: -scores[b])
        lists[bk] = cands[:want[bk]]

    chosen = []                                               # naizmenično: uk, na, ostalo, uk, na...
    while any(lists.values()):
        for bk in ("uk", "na", "other"):
            if lists[bk]:
                chosen.append(lists[bk].pop(0))
    for b in pool:                                            # dopuna ako nekom regionu fali ptica
        if len(chosen) >= count:
            break
        if b not in chosen:
            chosen.append(b)

    for b in chosen[:count]:
        info = BIRDS[b]
        print(f"     • {b} [{info['region']}]{' [sezona]' if seasonal(b) else ''}")
    return chosen[:count]


# ---------------------------------------------------------------------------
# 2) ISTRAŽIVANJE KLJUČNIH REČI
# ---------------------------------------------------------------------------
def usable_keyword(phrase, animal):
    k = re.sub(r"[^a-z0-9\s'-]", " ", phrase.lower())
    k = re.sub(r"\s+", " ", k).strip()
    n = len(k.split())
    if n < 2 or n > 5 or len(k) > TAG_MAX_LEN + 10:
        return None
    if not mentions_animal(k, animal) or set(k.split()) & NON_MERCH_WORDS or find_blocked(k):
        return None
    if not (set(tokens(k)) - set(tokens(animal))) <= INTENT_WORDS:      # nešto što nije kupac/prilika/proizvod
        return None
    return k


def research_keywords(animal):
    """Stvarne pretrage vezane za životinju (Google autosuggest). Vraća listu fraza."""
    if not USE_AUTOSUGGEST:
        return []
    seeds = [f"{animal} ", f"{animal} gift", f"{animal} gifts for", f"{animal} lover", f"funny {animal}",
             f"cute {animal}", f"{animal} shirt", f"{animal} sticker", f"{animal} lovers", f"{animal} bird",
             f"{animal} birding", f"{animal} christmas"]
    found, seen = [], set()
    for seed in seeds:
        for s in google_suggest(seed):
            k = usable_keyword(s, animal)
            if k and phrase_key(k) not in seen and phrase_key(k) != phrase_key(animal):
                seen.add(phrase_key(k))
                found.append(k)
        time.sleep(0.3)
    print(f"  -> Pronađeno {len(found)} stvarnih fraza pretrage za '{animal}'.")
    return found[:40]


# ---------------------------------------------------------------------------
# 3) KONCEPTI: formula iz tvojih prodaja, prilagođena pticama
#    - "idiom":     idiom o pticama nacrtan DOSLOVNO + relatable humor (introverti, umor, kafa...)
#    - "birder":    šala koju razumeju samo birderi (lifer, life list, dipped...)
#    - "character": ptica sa karakterom ("Birds with opinions"), rečenica u oblačiću ili bez teksta
# ---------------------------------------------------------------------------
BEST_SELLERS = """Proven formula from the owner's other animal shop (real sales data):
- "My Ducks Are Not In A Row - Funny Chaos ADHD Mental Health Meme" (41 sales, best seller): a well-known idiom drawn LITERALLY with birds + relatable chaos humor
- "Lazy Turtle", "Winter Assassin White Stoat Hiding", "Majestic Running Basset Hound Flying Ears": animals with strong character and action
This shop: "Feathered Gossip - Birds with opinions." Sassy, nosy, dramatic little birds and in-jokes for birdwatchers.
Buyers: birdwatchers (a hobby growing fast with Gen Z and millennials), backyard and garden bird lovers, and people buying them a gift."""

CONCEPT_TYPES = {
    "idiom": ("IDIOM DOSLOVNO",
              "a well-known English idiom or saying about birds drawn LITERALLY with the {animal} (night owl, early bird, "
              "winging it, a little bird told me, ruffled feathers, birds of a feather, bird brain, odd bird, empty nest, "
              "pecking order, free as a bird, under my wing...) or a pun on this species' name or real behavior + relatable "
              "humor about the BUYER: introverts, tiredness, coffee, anxiety, overthinking, Mondays, social battery, chaos. "
              "The buyer must think 'this is so me'. The bird is {animal}."),
    "birder": ("BIRDER SALA",
               "an insider joke only real birdwatchers get, starring the {animal}: lifer, life list, dipped (missed the "
               "bird), twitching, first of year, dawn chorus, patch birding, spark bird, binoculars always ready, the bird "
               "app, waiting hours for a bird, stopping mid-sentence for birdsong, little brown birds you can't identify, "
               "partners waiting in the car. The text is about the BIRDER (the buyer), never a generic 'I love birds'."),
    "character": ("PTICA SA KARAKTEROM",
                  "the {animal} as a character with a strong opinion or attitude based on REAL behavior of this species "
                  "(territorial robin, loud wren, nosy blue tit, patient heron, collector magpie, judgy owl...). Brand voice: "
                  "'Birds with opinions.' Text is optional: none, or 1-6 words the bird says in a speech bubble."),
}
# Način pravljenja slika:
#   "muse"   (podrazumevano) = Muse Image 2: 4 dizajna iste ptice na JEDNOJ slici (2x2), bot ih seče, proverava,
#            uvećava AI upscalerom i skida pozadinu. Detaljniji stil, tekst u luku sa belim obrubom slova.
#   "zturbo" = stari način: Z-Image Turbo, jedan jednostavan dizajn po slici, tekst u lenti.
IMAGE_ENGINE = os.getenv("IMAGE_ENGINE", "muse").strip().lower()
_MUSE = IMAGE_ENGINE != "zturbo"
ANIMALS_PER_RUN = env_int("BIRDS_PER_RUN", env_int("ANIMALS_PER_RUN", 6 if _MUSE else 5))
DESIGNS_PER_ANIMAL = min(4, env_int("DESIGNS_PER_BIRD", env_int("DESIGNS_PER_ANIMAL", 4))) if _MUSE else \
    env_int("DESIGNS_PER_BIRD", env_int("DESIGNS_PER_ANIMAL", 5))
IDIOMS_PER_ANIMAL = min(DESIGNS_PER_ANIMAL, env_int("IDIOMS_PER_BIRD", 2))
BIRDER_PER_ANIMAL = min(DESIGNS_PER_ANIMAL - IDIOMS_PER_ANIMAL,
                        env_int("BIRDER_PER_BIRD", 1 if _MUSE else 2))   # ostatak su "karakter"
# Ptica se šalje ako ima bar ovoliko dizajna (ranije 3: ptica sa 2 gotove slike se bacala, a slike su već plaćene)
MIN_DESIGNS_PER_ANIMAL = max(1, min(env_int("MIN_DESIGNS_PER_BIRD", 2), DESIGNS_PER_ANIMAL))
# Tvoji postojeći hitovi: bot ih nikad ne pravi ponovo, samo varijacije
OWN_BESTSELLER_TITLES = ["My Ducks Are Not In A Row - Funny Chaos ADHD Mental Health Meme",
                         "Danger Candy Neon Poison Dart Frog Aesthetic", "Lazy Turtle", "Winter Assassin White Stoat Hiding",
                         "Majestic Running Basset Hound Flying Ears"]
OWN_BESTSELLER_TEXTS = ["MY DUCKS ARE NOT IN A ROW", "DANGER CANDY", "WINTER ASSASSIN"]

# Prezasićene ili zaštićene fraze (dopuni preko blocked_terms.txt)
# Psovke (i cenzurisane: f*ck, sh!t...) ne idu u dizajn, naslov, opis ni tagove
PROFANITY_RE = re.compile(
    r"(?i)(?<![a-z])(f+[u*@#!]+c+k+\w*|f\*+k\w*|fck\w*|sh[i1!*]+t+\w*|bitch\w*|b\*+tch\w*|ass ?hole\w*|dick\w*|cunt\w*|"
    r"damn\w*|wtf|stfu|af|bastard\w*|piss\w*|crap\w*|bullsh\w*|motherf\w*|hell no|go to hell|"
    # PTICE: dvosmislene igre reči sa imenima ptica (tit, booby, cock, shag, pecker...)
    r"tits|titties|boob\w*|cocks?|shags?|shagging|pecker\w*|nice rack|horny|sexy|thicc|sucks?|sucky|sucked)(?![a-z])")

SATURATED_RE = re.compile(
    r"(?i)\b(not my circus|not my monkeys|keep calm|live laugh love|this is fine|good vibes only|but first coffee|"
    r"i do what i want|nope not today|resting [a-z]+ face|hangry|wine o.?clock|what the duck|duck it|"
    r"cute but psycho|i('?m| am) just here for|my therapist|"
    # PTICE: fraze kojih je Redbubble već pun (videli smo ih u pretrazi) ili su stihovi pesama / TV
    r"easily distracted by birds|bird nerd|rather be birding|can'?t talk,? (now,? )?i'?m birding|sorry i'?m late,? i saw a bird|"
    r"this nerd watches birds|murder is wrong|birds aren'?t real|bird is the word|put a bird on it|three little birds|"
    r"free ?bird|rockin'? robin|blackbird singing|crazy bird lady|just a girl who loves birds)\b")

TYPE_PADDING = {
    "idiom": ["funny saying", "relatable humor", "introvert", "funny bird", "bird pun", "sarcastic"],
    "birder": ["birding humor", "birdwatching", "bird watcher", "birder gift", "gift for birders", "life list"],
    "character": ["funny bird", "cute bird", "birds with opinions", "bird lover", "cartoon bird"],
}


def research_theme_keywords():
    """Stvarne pretrage za teme koje ti prodaju (ADHD, introvert, anksioznost...). Vraća [] ako autosuggest ne radi."""
    if not USE_AUTOSUGGEST:
        return []
    seeds = ["birding gift", "bird watching gift", "funny birding", "birder", "birdwatcher", "bird lover gift",
             "funny bird sticker", "night owl", "introvert sticker", "funny coffee sticker", "backyard birds",
             "garden birds"]
    found, seen = [], set()
    for seed in seeds:
        for s in google_suggest(seed):
            k = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s'-]", " ", s.lower())).strip()
            if not (2 <= len(k.split()) <= 5) or set(k.split()) & NON_MERCH_WORDS or find_blocked(k):
                continue
            if phrase_key(k) not in seen:
                seen.add(phrase_key(k))
                found.append(k)
        time.sleep(0.3)
    print(f"  -> Pronađeno {len(found)} stvarnih pretraga za teme (birding, night owl, introvert...).")
    return found[:30]


STYLE_RULES_ZTURBO = """DESIGN RULES (brand style): ONE cute, chubby, round cartoon bird of the given species with the REAL colors and markings
listed for it (birdwatchers notice every mistake), flat vector look, thick dark navy outline around everything, flat solid
colors, no gradients, no texture. For idiom and birder concepts the text sits in a ribbon banner with a thick dark outline at
the bottom. For character concepts the text (if any) is in a white speech bubble with a thick dark outline next to the bird's
head. Few details, simple props, no thin lines. Text 2-5 short words (long words get misspelled), big and readable
at thumbnail size (3-4 cm). The bird has a clear facial expression or action."""
PERCH_RULE_ZTURBO = """The bird stands on the
banner, on a short branch or on a prop, never on bare ground, and nothing is drawn under it (no shadow, no puddle)."""
TEXT_RULE_ZTURBO = """- text: the exact phrase on the design, ENGLISH, 2-5 SHORT common words, max 26 characters, no word longer than 9 letters
  (the image generator misspells long words: say "bins" not "binoculars"), only letters, numbers, spaces, apostrophes, ! and ?.
  REQUIRED for idiom and birder. For character: "" (no text) or 1-5 words the bird says."""
STYLE_RULES_MUSE = """DESIGN RULES (brand style): a small funny cartoon SCENE that tells the joke at a glance, like a best-selling t-shirt
illustration: ONE cute, chubby, very expressive bird of the given species with the REAL colors and markings listed for it
(birdwatchers notice every mistake), rich detail, soft cel shading, dark outlines, plus 1-2 props that ARE the joke. A
non-bird companion animal (hedgehog, squirrel, worm...) is allowed only when the joke needs it. The text is arched above
or below the scene in bold black hand-lettering (it is drawn by the generator, so keep it short and common). The face shows
the joke: the expression must match the text exactly (whispering = sly smile, tired = half-closed eyes, grumpy = glare).
The bird's pose is calm and still: wings folded against the body or spread wide and still (never flapping, never motion
lines), so the generator draws exactly two wings and two legs."""
PERCH_RULE_MUSE = """The bird sits or stands
on a short branch, on a prop or inside a prop (a mug, a nest, a hat), or glides with wings spread; nothing is drawn under it
(no shadow, no puddle, no ground)."""
TEXT_RULE_MUSE = """- text: the exact phrase on the design, ENGLISH, 2-7 common words, max 34 characters, no word longer than 11 letters,
  only letters, numbers, spaces, apostrophes, ! and ?. REQUIRED for idiom and birder. For character: "" (no text) or 1-6
  words the bird says."""


def build_concept_prompt(slots, theme_kw, animal_kw, avoid_titles, avoid_texts, feedback, today, banned_words=()):
    slot_lines = []
    for s in slots:
        label = CONCEPT_TYPES[s["type"]][1].replace("{animal}", s.get("animal") or "")
        fixed = f' (animal = "{s["animal"]}")' if s.get("animal") else ""
        bird = s.get("animal") or ""
        chroma = chroma_for(bird)
        slot_lines.append(f'- slot "{s["id"]}" type={s["type"]}{fixed}: {label}\n'
                          f'  REAL MARKINGS of the {bird} (never contradict them): {bird_info(bird)["marks"]}.\n'
                          f'  Props must NOT use these colors (the background is {chroma[0]} and would erase them): '
                          f'{chroma[2].rstrip(",")}.')
    kw_lines = "\n".join(f"- {k}" for k in theme_kw[:25]) or "- (live data unavailable)"
    for a, kws in animal_kw.items():
        if kws:
            kw_lines += f"\nSearches for {a}: " + ", ".join(kws[:12])
    seasons = active_seasons(today)
    season_line = ("Upcoming season: " + "; ".join(s["brief"] for s in seasons) +
                   ". At most 1-2 idiom concepts may fit it, the rest must be evergreen.\n") if seasons else ""
    titles_block = "\n".join(f"- {t}" for t in avoid_titles[-60:]) or "- (none)"
    texts_block = ", ".join(avoid_texts[-300:]) or "(none)"
    style_rules, perch_rule, text_rule = (STYLE_RULES_MUSE, PERCH_RULE_MUSE, TEXT_RULE_MUSE) if _MUSE else \
        (STYLE_RULES_ZTURBO, PERCH_RULE_ZTURBO, TEXT_RULE_ZTURBO)
    fix_block = ("\nFIX THESE PROBLEMS FROM YOUR PREVIOUS ANSWER:\n" + "\n".join(f"- {f}" for f in feedback[:15]) + "\n") if feedback else ""
    return f"""You are the creative director and SEO expert of "Feathered Gossip", a Redbubble sticker and t-shirt shop with funny birds. Today is {today.strftime('%B %d, %Y')}.

WHAT SELLS:
{BEST_SELLERS}
People buy stickers that say something about THEM, not just a picture of a bird.

REAL GOOGLE SEARCHES (use for tags and wording when they fit; ignore anything off-topic):
{kw_lines}
{season_line}
CREATE TWO DIFFERENT CONCEPTS FOR EACH SLOT (same slot id twice; the second one is a backup with a completely different joke):
{chr(10).join(slot_lines)}

ALREADY USED, never repeat or paraphrase these titles:
{titles_block}
ALREADY USED phrases (never reuse or closely imitate): {texts_block}
BANNED WORDS in the "text" field (these jokes were just used; pick completely different ideas): {", ".join(banned_words) or "(none)"}
{fix_block}
{style_rules}
ANATOMY (very important): a real bird has exactly TWO WINGS and TWO LEGS and NO ARMS, NO HANDS, NO FINGERS. The bird NEVER
holds, clutches, grips or carries anything, never has crossed arms, hands on hips or a thumbs up. Props are placed like this:
binoculars or a camera HANG on a strap around its neck, a hat or beanie sits on its head, a small light thing (twig, tiny
note) can be in its beak, a mug, book, phone or alarm clock stands NEXT TO the bird or the bird stands ON it. Wings may only
be folded, spread or raised. The attitude comes from the face, posture and the prop, never from human gestures.
EXACTLY ONE BIRD and NO PEOPLE in every scene: an idiom about a group (pecking order, birds of a feather, flock) is shown with
the one bird and props, and a joke about a birder is shown with the bird itself acting as the birder. {perch_rule}
FORBIDDEN: brands, apps and organizations (eBird, Merlin, Audubon, RSPB...), sports teams (never plural team-like bird names such
as cardinals, blue jays, orioles, ravens, eagles, falcons, hawks, penguins, pelicans - always singular), characters from
movies/cartoons/games (Tweety, Woody Woodpecker, Road Runner, Duolingo owl, Angry Birds...), song lyrics, celebrity names,
trademarked or overused phrases (e.g. "Easily distracted by birds", "Bird nerd", "I'd rather be birding", "Sorry I'm late I saw a
bird", "Birds aren't real", "Keep calm", "This is fine"), copying other people's designs, profanity of any kind, also censored
ones, and NO double meanings or sexual puns on bird names (tit, booby, cock, shag, woodpecker, swallow) - the humor must stay
clean and family-friendly. Never anything that harms birds (no hunting, no cages, no dead birds).

FIELDS FOR EVERY CONCEPT
- slot: copy the slot id exactly. type: copy the type.
- animal: copy the given bird species exactly.
- concept: one sentence: what is seen and why it is funny.
{text_rule}
- visual_scene: max 35 words, English: exactly what is drawn: the bird (with its real markings), the LITERAL depiction of the
  phrase, pose, facial expression, props and their colors (state every color) and WHERE each prop is (around the neck, on the
  head, next to the bird, under its feet). Never the words holding, clutching, gripping, hands or arms. No background, no
  frame, no text in the scene, no grass, ground or water under the feet. Follow the color rule of the slot.
  The text must make sense ON ITS OWN to a stranger who only sees the sticker (no hidden backstory: "Ask The Car" or
  "Just A Reed" need an explanation, so they are bad). Keep idioms complete ("A Little Bird Told Me", never "A Bird Told Me").
  If the joke is about an object (a reed, a nest, a list), that object MUST be drawn.
  EVERY prop must belong to THIS joke (an "empty nest" joke shows an empty nest, not coffee mugs; a "missed it" joke shows
  the bird just missing something). Max 2 props. No random props that have nothing to do with the text.
- The joke must be TRUE for this species: never call a colorful bird (bullfinch, robin, goldfinch...) a "little brown job"
  or "LBB", never call a rare or exotic bird (shoebill, puffin...) common.
- title: max 70 characters, format "<Phrase or character> - <3-6 words a buyer searches>", modeled on
  "My Ducks Are Not In A Row - Funny Chaos ADHD Mental Health Meme" (e.g. "Dipped Again - Funny Birding Humor Blue Tit Birder").
  The species name must be in the title. Never the words gift, present, sticker, design, shirt, t-shirt, hoodie, poster,
  Redbubble in the title (gift searches go into tags and the description).
- primary_keyword: main search phrase, 2-4 words, lowercase (e.g. "funny blue tit", "birding humor", "night owl introvert").
- tags: exactly 15 lowercase tags (1-3 words) that a buyer would type: the phrase and its short parts, the species, birding words
  (birding, birdwatching, bird watcher, birder gift, backyard birds / garden birds), the theme (introvert, coffee lover...), humor
  words (funny, sarcastic), who it is for. At most 2 gift tags (e.g. "birding gifts" + "gift for birders"), never "gift" or
  "gifts" alone. No filler words (art, design, cool, new, awesome, trending, best), no brands, and NO
  product names (sticker, shirt, t-shirt, tee, hoodie, mug, poster, case, bag, apparel...).
- description: SEO description for Google, 2-3 natural sentences, 220-420 characters. The FIRST sentence (within the first 150
  characters) must contain the exact phrase from "text" (if there is one), the species name and the primary_keyword, written
  naturally (Google shows only the start). Then say what the artwork shows and who will relate to it, and naturally work in 2-3
  related phrases people search (e.g. "birding humor", "gift for birders", "bird watcher gift", "<species> lover", "backyard birds").
  Readable for humans, not a keyword list, no repeated words, the species name at most twice, the word "gift" at most once,
  and NEVER a list of buyers ("for him or her", "mom or dad", "men and women", "kids and adults"). NEVER name products or
  where to put it (no sticker, shirt, tee, hoodie, mug, poster, laptop, water bottle, notebook...). No prices, shipping,
  quality claims, hashtags, emojis or URLs.
- Every text must be a DIFFERENT joke from all already used phrases, not the same idea with other filler words
  ("Winging It Daily" after "Totally Winging It" is a repeat).

Return ONLY a JSON array with exactly {2 * len(slots)} objects (TWO per slot, the second is a backup with a completely
different joke) with the keys: slot, type, animal, concept, text, visual_scene, title, primary_keyword, tags, description."""


def clean_title(raw, animal):
    t = re.sub(r"[\"“”`]", "", str(raw))
    t = TITLE_BANNED_RE.sub(" ", t)
    had_gift = bool(TITLE_GIFT_RE.search(t))
    t = TITLE_GIFT_RE.sub(" ", t)
    t = re.sub(r"(?i)\b(for|and|&)\s*$", "", t.strip())
    if had_gift and re.search(r"(?i)\b(birding|birder|bird watching|birdwatching|funny)\s*$", t):
        t += " Humor"                                    # "Funny Bullfinch Birding Gift" -> "... Birding Humor"
    t = re.sub(r"\s+[-–—|]\s+|:\s+", " - ", t, count=1)          # "Fraza: opis" / "Fraza | opis" -> "Fraza - opis"
    t = re.sub(r"\s+", " ", t).strip(" -–—:|,.;!")
    t = smart_title(t)
    if not t:
        t = f"Funny {smart_title(animal)}"
    if not mentions_animal(t, animal):
        if " - " in t:
            head, tail = t.split(" - ", 1)
            t = f"{head} - {smart_title(animal)} {tail}"
        else:
            t = f"{t} - Funny {smart_title(animal)}"
    if len(t) > TITLE_MAX and " - " in t:
        head, tail = t.split(" - ", 1)
        tail = shorten(tail, max(8, TITLE_MAX - len(head) - 3))
        t = f"{head} - {tail}" if tail else head
    return shorten(t, TITLE_MAX)


def shorten(text, limit):
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if text[limit] != " " and " " in cut:
        cut = cut[:cut.rfind(" ")]
    words = cut.split()
    while words and words[-1].lower() in {"and", "for", "the", "of", "with", "a", "an", "&", "to", "in", "on", "-", "your", "my"}:
        words.pop()
    return " ".join(words).strip(" -–—:|,.")


def fallback_description(animal, title, concept):
    head = title.split(" - ")[0]
    concept = concept.strip().rstrip(".") or f"a funny cartoon {animal}"
    return (f"{head}: {concept[:1].lower() + concept[1:]}. A funny {animal} illustration for anyone who feels this "
            f"every day, and a fun gift idea for friends, coworkers and {animal} lovers.")


def clean_description(raw, animal, title, concept):
    d = re.sub(r"<[^>]+>", " ", str(raw))
    d = re.sub(r"https?://\S+|www\.\S+", " ", d)
    d = re.sub(r"#\w+", " ", d)
    d = re.sub(r"[\U00010000-\U0010ffff☀-➿]", "", d)
    d = re.sub(r"\s+", " ", d).strip()
    sentences = re.split(r"(?<=[.!?])\s+", d)
    d = " ".join(s for s in sentences if s and not CLAIM_RE.search(s) and "redbubble" not in s.lower()
                 and not PRODUCT_RE.search(s)).strip()          # bez naziva proizvoda (sticker, hoodie, mug...)
    if len(d) > DESC_MAX:
        cut = d[:DESC_MAX]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "), cut.rfind(".") if cut.endswith(".") else -1)
        d = cut[:end + 1] if end > 120 else cut[:cut.rfind(" ")].rstrip(" ,;:-") + "."
    if len(d) < 80:
        d = fallback_description(animal, title, concept)
        if PRODUCT_RE.search(d):                                 # koncept sam pominje proizvod
            d = PRODUCT_RE.sub("design", d)
    return fix_acronyms(d[:DESC_MAX])


def clean_banner_text(raw):
    t = unicodedata.normalize("NFKD", str(raw)).encode("ascii", "ignore").decode()
    t = t.replace("’", "'")
    t = re.sub(r"[^A-Za-z0-9 '!?&-]", " ", t)
    return re.sub(r"\s+", " ", t).strip().upper()


_HOLD_VERBS = (r"holding|holds|hold|clutching|clutches|clutch|gripping|grips|grip|grasping|grasps|grasp|carrying|"
               r"carries|carry|hugging|hugs|hug|cradling|cradles|cradle|balancing|balances|balance|waving|waves|wave|"
               r"raising|raises|raise|lifting|lifts|lift|sipping|sips|sip|drinking|drinks|drink|reading|reads|read|"
               r"scrolling|scrolls|scroll|typing|types|type|writing|writes|write|pointing|points|point")


def sanitize_anatomy(scene):
    """Ptica nema ruke: generator za 'holding a cup' crta ruke POTRED krila. Scena se prepisuje tako da ništa ne drži:
    dvogled visi oko vrata, šolja/telefon/knjiga stoje PORED ptice, ljudski gestovi postaju poza krila."""
    s = scene
    s = re.sub(r"(?i)\b(arms?|wings?) (crossed|folded)\b|\b(crossed|folded) (arms?|wings?)\b", "wings folded tight", s)
    s = re.sub(r"(?i)\b(hands?|wings?|fists?) on (its |his |her |the )?hips\b", "chest puffed out", s)
    s = re.sub(r"(?i)\b(giving |gives |with |doing )?(a |an |two )?thumbs?[- ]up\b", "with a proud grin", s)
    s = re.sub(r"(?i)\b(facepalm\w*|face-palm\w*|shrug\w*|salut\w*|clapping|claps)\b", "eyes rolled", s)
    # dvogled i foto-aparat: uvek na kaišu oko vrata
    s = re.sub(r"(?i)\b(looking|peering|peeking|staring|squinting|gazing) (out )?(through|into|in) (a pair of |its |his |her |tiny |"
               r"little |giant |big |huge |small |oversized |\w+ ){0,3}(binoculars?|camera)\b",
               r"wearing \5 on a strap around its neck", s)
    s = re.sub(r"(?i)\b(holding|holds|clutching|clutches|gripping|grips|carrying|carries|raising|lifting|with)\s+"
               r"((?:a pair of |its |his |her |tiny |little |giant |big |huge |small |oversized |\w+ ){0,3})(binoculars?|camera)\b",
               r"wearing \2\3 on a strap around its neck", s)
    s = re.sub(r"(?i)\b(using|with) (its|one|a|both) (wing|wings|wingtip|wingtips|foot|feet) to\b", "", s)
    s = re.sub(r"(?i)\b(is |are )?(" + _HOLD_VERBS + r")( up| onto| on| out)?\b", "next to", s)
    s = re.sub(r"(?i)\b(up )?(to|against|in front of) (its|his|her) (eyes?|face|beak)\b", "", s)
    s = re.sub(r"(?i)\b(in|under|between|with) (its|his|her|both|one) (hands?|arms?|wings?|wingtips?)\b", "", s)
    s = re.sub(r"(?i)\b(hands?|arms?|fingers?|thumbs?|fists?|paws?|palms?|elbows?)\b", "wings", s)
    if re.search(r"(?i)binocular|camera", s) and not re.search(r"(?i)neck", s):
        s += ", binoculars hanging on a strap around its neck" if re.search(r"(?i)binocular", s) else ", camera hanging on a strap around its neck"
    s = re.sub(r"(?i)\bnext to (next to |in |on |into |at |with |through |onto )+", "next to ", s)
    s = re.sub(r"(?i)\b(a|an|the) (a|an|the)\b", r"\2", s)
    s = re.sub(r"\s+,", ",", re.sub(r"\s{2,}", " ", s)).strip(" ,")
    return s


# Reči po kojima se prepoznaje idiom/igra reči o pticama (dizajn tipa "idiom" mora da sadrži bar jednu ili ime vrste)
IDIOM_WORDS = {singular(w) for w in """
bird birds early night owl owls feather feathers feathered wing wings winging nest nests nesting flock flocking peck pecking
pecked beak beaks tweet tweets tweeting chirp chirpy cuckoo crow crows duck ducks goose geese hen hens chick chicks roost
roosting coop perch perched perching fly flying flew flight fledge fledgling hatch hatched egg eggs plume preen preening
ruffle ruffled molt molting moult squawk squawking caw cawing hoot hooting coo cooing gull gullible swan lark robin robins
birdbrain songbird
crown crest cap mask bib collar tail tails bill beak plume breast chest throat tuft tufts horn horns stripe song sing
singing sings migrate migrating perch talon talons claw claws
""".split()}


FILLER_WORDS = {"i", "im", "am", "a", "an", "the", "is", "it", "its", "my", "me", "you", "your", "of", "to", "in", "on",
                "and", "or", "so", "very", "really", "just", "still", "again", "today", "daily", "totally", "simply",
                "always", "all", "be", "being", "not", "no", "this", "that", "are", "was", "bird", "birding", "birder",
                "s", "t", "m", "dont", "don"}


FILLER_WORDS |= {"total", "another", "here", "now", "definitely", "added", "ever", "every", "much", "too", "more", "one",
                 "some", "for", "with", "at", "by", "we", "he", "she", "they", "our", "his", "her", "out", "up", "get", "got"}
SPECIES_WORDS = {t for b in BIRDS for t in tokens(b)} - FILLER_WORDS
# Glavne reči šala koje se lako ponavljaju: dve fraze sa istom ovakvom rečju u skorijoj istoriji = ista ideja
ANCHOR_WORDS = {singular(w) for w in """lifer lifers dip dipped dipping wait waiting early night winging wing ruffled ruffle
peck pecking nest yard patch list twitch twitching chorus spark scope binocular binoculars feeder seed map lost inspector
judge judging coffee sleep nap alarm morning mornings""".split()}
RUN_TEXTS = []          # fraze prihvaćene u OVOM pokretanju (stroža provera: ni jedna zajednička glavna reč)


def text_core(text):
    """Glavne reči fraze: 'TOTALLY WINGING IT' i 'WINGING IT DAILY' -> {'winging'} (ista ideja, drugačije reči)."""
    return {w for w in tokens(text) if w not in FILLER_WORDS}


def repeat_of(text, cores, recent_texts):
    """Vraća raniju frazu koja je ista ideja, ili None.
    - u OVOM pokretanju: bilo koja zajednička glavna reč (osim imena ptica) = ponavljanje
      ('Still Waiting Here' / 'Still Waiting For Juncos', 'Early Bird Pain' / 'Early Bird Chaos')
    - u skorijoj istoriji (40 fraza): zajednička 'udarna' reč (lifer, waiting, early, winging...)
    - u celoj istoriji: ista glavna reč/reči (similar_text)."""
    core = text_core(text) - SPECIES_WORDS
    for prev in RUN_TEXTS:
        if core & (text_core(prev) - SPECIES_WORDS):
            return prev
    for prev in recent_texts[-40:]:
        if core & (text_core(prev) - SPECIES_WORDS) & ANCHOR_WORDS:
            return prev
    return similar_text(text, cores)


def similar_text(text, cores):
    """Vraća već korišćenu frazu sa istom idejom (ista glavna reč/reči), ili None."""
    core = text_core(text)
    if not core:
        return None
    for prev_core, prev_text in cores:
        if not prev_core:
            continue
        if core <= prev_core or prev_core <= core or len(core & prev_core) / len(core | prev_core) >= 0.6:
            return prev_text
    return None


AUDIENCE_RE = re.compile(r"(?i)\b(him|her|men|women|dad|mom|kids|adults|boys|girls)\b")


def description_problems(desc, animal):
    """Opis koji liči na spisak ključnih reči Redbubble može da proglasi 'tag spamom' (niži nivo naloga)."""
    problems = []
    low = desc.lower()
    dup = re.search(r"\b(\w+(?: \w+)?) \1\b", low)
    if dup:
        problems.append(f"ponovljene reči '{dup.group(0)}'")
    if len(re.findall(r"\bgifts?\b", low)) > 2:
        problems.append("reč 'gift' više od 2 puta")
    if len(AUDIENCE_RE.findall(low)) > 2:
        problems.append("nabrajanje kupaca (him/her, mom/dad, men/women, kids...)")
    if low.count(animal.lower()) > 3:
        problems.append(f"ime ptice '{animal}' više od 3 puta")
    return problems


def normalize_tag(tag, title_key=None):
    t = str(tag).lower().replace("#", " ")
    t = re.sub(r"[^a-z0-9 '-]", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" -'")
    if not t or len(t) > TAG_MAX_LEN or len(t.split()) > 4 or len(t) < 3:
        return None
    if t in GENERIC_TAGS or set(re.split(r"[ -]", t)) & (NON_MERCH_WORDS | PRODUCT_WORDS | {"vs", "versus", "t"}) or find_blocked(t):
        return None
    if PROFANITY_RE.search(t):
        return None
    if title_key and phrase_key(t) == title_key:
        return None
    return t


MAX_GIFT_TAGS = 2


def clean_tags(raw, animal, title, keywords, extra_pools=(), allowed_extra=None):
    """Tačno 15 različitih tagova; životinja je uvek među njima.
    Tag sa imenom životinje mora da se oslanja SAMO na reči kupca/teme (INTENT_WORDS) ili na reči iz ovog dizajna
    (scena, fraza, koncept): tako otpadaju 'pug skull', 'poodle skirt', 'llama vs alpaca'."""
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, list):
        raw = []
    title_key = phrase_key(title)
    out, seen = [], set()
    animal_tags = 0
    gift_tags = 0
    animal_tokens = set(tokens(animal))
    allowed = INTENT_WORDS | set(allowed_extra or ())

    def add(tag, force=False):
        nonlocal animal_tags, gift_tags
        if len(out) >= TAGS_COUNT:
            return False
        t = animal if force else normalize_tag(tag, title_key)
        if not t:
            return False
        key = phrase_key(t)
        if key in seen:
            return False
        # Najviše 2 poklon-taga po dizajnu ("birding gifts" i jedan za ciljnu grupu). Samo "gift"/"gifts" je preširoko
        # (Redbubble ga navodi kao primer lošeg taga), a 5-7 varijanti istog poklona troši mesta koja mogu da donesu
        # druge pretrage.
        is_gift = bool(re.search(r"\b(gifts?|presents?)\b", t))
        if is_gift and not force:
            if re.fullmatch(r"(gifts?|presents?)( ideas?)?", t) or gift_tags >= MAX_GIFT_TAGS:
                return False
        has_animal = mentions_animal(t, animal)
        if has_animal and not force:
            extra = set(tokens(t)) - animal_tokens
            if not extra <= allowed or extra == {"animal"}:
                return False
            if animal_tags >= MAX_ANIMAL_TAGS:
                return False
        seen.add(key)
        out.append(t)
        animal_tags += 1 if has_animal else 0
        gift_tags += 1 if is_gift else 0
        return True

    add(animal, force=True)
    for t in raw:
        add(t)
    for pool in [keywords, *extra_pools, [tpl.format(a=animal) for tpl in ANIMAL_TAG_TEMPLATES], PADDING_TAGS]:
        for t in pool:
            if len(out) >= TAGS_COUNT:
                break
            add(t)
    return out[:TAGS_COUNT]


def clean_concept(raw, slot, ctx):
    """Vraća (design, []) ili (None, [problemi]). Sve što se može popraviti popravlja se u kodu."""
    if not isinstance(raw, dict):
        return None, ["objekat nije validan JSON objekat"]
    issues = []
    ctype = slot["type"]

    if slot.get("animal"):
        animal = slot["animal"]
    else:
        animal = valid_animal(raw.get("animal", ""))
        if not animal:
            return None, [f"animal '{raw.get('animal', '')}' nije validno ime životinje"]
        animal = " ".join(singular(w) for w in animal.split())

    concept = re.sub(r"\s+", " ", str(raw.get("concept", ""))).strip()
    text = clean_banner_text(raw.get("text", ""))
    words = text.split()
    # Muse Image 2 piše tekst mnogo bolje od Z-Image Turbo, pa su granice šire (manje odbijenih koncepata)
    max_words, max_chars, max_word, char_words = (7, 34, 11, 6) if _MUSE else (5, 26, 9, 5)
    if ctype in ("idiom", "birder"):
        if not (2 <= len(words) <= max_words) or not (5 <= len(text) <= max_chars):
            issues.append(f"text '{text}' mora imati 2-{max_words} reči i najviše {max_chars} karaktera "
                          f"(duge fraze generator piše sa greškom)")
    long_words = [w for w in re.findall(r"[A-Za-z']+", text) if len(w.replace("'", "")) > max_word]
    if long_words:
        issues.append(f"text '{text}' ima predugu reč {long_words[0]} (najviše {max_word} slova; generator je piše "
                      f"pogrešno) - koristi kraće reči")
    if ctype == "idiom" and text and not (set(tokens(text)) & (IDIOM_WORDS | set(tokens(animal)))):
        issues.append(f"text '{text}' nije idiom o pticama: mora sadržati pravi idiom (night owl, early bird, winging it, "
                      f"ruffled feathers, empty nest, pecking order...) ili igru reči sa imenom vrste")
    elif ctype == "character" and text and (not (1 <= len(words) <= char_words) or len(text) > max_chars):
        issues.append(f"text '{text}' za character mora biti prazan ili 1-{char_words} reči (najviše {max_chars} karaktera)")
    if text and canon(text) in ctx["texts"]:
        issues.append(f"text '{text}' je već korišćen")
    elif text:
        same_idea = repeat_of(text, ctx.get("cores", []), ctx.get("recent_texts", []))
        if same_idea:
            issues.append(f"text '{text}' je ista ideja kao već korišćena fraza '{same_idea}': smisli potpuno drugu šalu")

    if _MUSE:
        style = "tekst u luku" if text else "bez teksta"
    else:
        style = "lenta" if ctype in ("idiom", "birder") else ("oblačić" if text else "bez teksta")

    scene = re.sub(r"\s+", " ", str(raw.get("visual_scene", ""))).strip().rstrip(".")
    if len(scene) < 25:
        issues.append("visual_scene je prekratak ili ga nema")
    elif not mentions_animal(scene, animal):
        scene = f"a cartoon {animal}: {scene}"
    _, _, _, chroma_words, replacement = chroma_for(animal)
    scene = chroma_words.sub(replacement, scene)     # boja pozadine ne sme biti na rekvizitima (nestala bi sa pozadinom)
    scene = sanitize_anatomy(scene)                  # bez ruku: ništa se ne drži, dvogled visi oko vrata
    crowd = re.search(r"(?i)\b(other|several|many|two|three|four|five|a group of|a flock of|a line of|a queue of|a row of|"
                      r"crowd|flock|queue|baby|babies|chicks)\b[^,.;]{0,25}\b(birds?|" + "|".join(
                          re.escape(w) + "s?" for w in set(tokens(animal)) - ANIMAL_COLOR_WORDS) + r"|chicks)\b"
                      r"|\b(person|people|man|woman|men|women|human|kid|child|children|hiker)s?\b", scene)
    if crowd:
        issues.append(f"visual_scene mora imati TAČNO JEDNU pticu i nijednu osobu (našao: '{crowd.group(0)}')")

    title = clean_title(raw.get("title", ""), animal)
    if len(title.split()) < 3 or len(title) < 15:
        issues.append(f"title '{title}' je prekratak")
    if phrase_key(title) in ctx["titles"]:
        issues.append(f"title '{title}' je duplikat ili previše sličan postojećem")
    off = TITLE_OFFTOPIC_RE.search(title)
    if off:
        issues.append(f"title '{title}' sadrži '{off.group(1)}': to nije tema dizajna")
    sat = SATURATED_RE.search(f"{text} {title}")
    if sat:
        issues.append(f"fraza '{sat.group(1)}' je prezasićena ili zaštićena, smisli drugu")
    bad = PROFANITY_RE.search(f"{text} {title} {concept} {raw.get('description', '')}")
    if bad:
        issues.append(f"sadrži psovku ili prost izraz ('{bad.group(1)}'), smisli čistu frazu")

    pk = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s'-]", " ", str(raw.get("primary_keyword", "")).lower())).strip()
    if not (2 <= len(pk.split()) <= 5):
        pk = " ".join(title.split(" - ")[0].lower().split()[:4])

    description = clean_description(raw.get("description", ""), animal, title, concept or scene)
    spam = description_problems(description, animal)
    if spam:
        if not ctx.get("last_attempt"):
            issues.append("description liči na spisak ključnih reči: " + "; ".join(spam) +
                          ". Napiši 2-3 prirodne rečenice, 'gift' najviše jednom, bez nabrajanja kupaca")
        else:                                       # poslednji pokušaj: ukloni ponovljene reči u kodu
            description = re.sub(r"(?i)\b(\w+(?: \w+)?) \1\b", r"\1", description)
    # SEO: Google u rezultatu prikazuje ~150 prvih znakova, pa fraza (ono što ljudi kucaju) i životinja moraju biti na početku.
    head = description[:170]
    seo_missing = []
    if text and canon(text) not in canon(head):
        seo_missing.append(f"tačnu frazu '{text.title()}'")
    if not mentions_animal(head, animal):
        seo_missing.append(f"reč '{animal}'")
    if seo_missing:
        if not ctx.get("last_attempt"):
            issues.append(f"description mora u PRVOJ rečenici (prvih 150 znakova) da sadrži {' i '.join(seo_missing)}")
        else:                                       # poslednji pokušaj: popravi u kodu umesto da se dizajn izgubi
            phrase = fix_acronyms(text.title()) if text else title.split(' - ')[0]
            lead = f"{phrase}: a funny {animal} cartoon" if canon(text) not in canon(head) or not text else f"A funny {animal} cartoon"
            description = shorten(f"{lead}. {description}", DESC_MAX)
    shown = set(tokens(scene)) | set(tokens(text)) | set(tokens(concept))
    tags = clean_tags(raw.get("tags", []), animal, title, ctx["keywords"].get(animal, []) + ctx["theme_keywords"],
                      extra_pools=[REGION_TAGS.get(bird_info(animal)["region"], []), TYPE_PADDING.get(ctype, [])],
                      allowed_extra=shown)

    blocked = find_blocked(" ".join([title, description, text, scene, concept, pk]))
    if blocked:
        issues.append(f"sadrži zaštićeni/brend pojam: {', '.join(blocked)}")

    if issues:
        return None, issues
    return {
        "type": ctype, "animal": animal, "concept": concept or scene, "text": text, "style": style,
        "visual_scene": scene, "title": title, "primary_keyword": pk, "description": description, "tags": tags,
    }, []


def generate_concepts(slots, theme_kw, animal_kw, today, history):
    old = [d for rec in history["animals"].values() for d in rec.get("designs", [])] + history.get("designs", [])
    avoid_titles = OWN_BESTSELLER_TITLES + [d["title"] for d in old if d.get("title")]
    # Ista fraza se NIKAD ne ponavlja (ni na drugoj ptici): tačno poklapanje se proverava protiv CELE istorije
    # (ranije samo poslednjih 150, pa su se vraćali "Free As A Bird", "Night Owl", "Odd Bird"...).
    # Slične fraze (isto jezgro reči) se proveravaju protiv poslednjih 150.
    all_texts = OWN_BESTSELLER_TEXTS + [d["text"] for d in old if d.get("text")]
    avoid_texts = all_texts[-300:]
    ctx = {
        "titles": {phrase_key(t) for t in avoid_titles},
        "texts": {canon(t) for t in all_texts},
        "keywords": animal_kw,
        "theme_keywords": theme_kw,
        "cores": [(text_core(t), t) for t in all_texts[-150:]],
        "recent_texts": [d["text"] for d in old if d.get("text")][-40:],
    }
    accepted = {}
    for start in range(0, len(slots), 8):                      # najviše 8 koncepata po pozivu: kraći, pouzdaniji JSON
        group = slots[start:start + 8]
        feedback = []
        for attempt in range(1, 4):
            ctx["last_attempt"] = attempt == 3
            todo = [s for s in group if s["id"] not in accepted]
            if not todo:
                break
            banned = sorted({w for t in RUN_TEXTS for w in text_core(t) - SPECIES_WORDS}
                            | {w for t in ctx["recent_texts"] for w in (text_core(t) - SPECIES_WORDS) & ANCHOR_WORDS})
            prompt = build_concept_prompt(todo, theme_kw, {a: k for a, k in animal_kw.items()
                                                            if any(s.get("animal") == a for s in todo)},
                                          avoid_titles, avoid_texts, feedback, today, banned)
            feedback = []
            try:
                txt = gemini(prompt, json_mode=True, label="koncepti",
                             validator=lambda t: isinstance(extract_json(t), (list, dict)))
                data = extract_json(txt)
                if isinstance(data, dict):
                    data = next((v for v in data.values() if isinstance(v, list)), [data])
            except Exception as e:
                print(f"  -> Pokušaj {attempt}: generisanje koncepata nije uspelo: {redact(e)[:150]}")
                continue
            for i, raw in enumerate(data):
                if not isinstance(raw, dict):
                    continue
                slot = next((s for s in todo if s["id"] == str(raw.get("slot", "")).strip()), None)
                if slot is None:                                   # bez id-a: po redu (dva koncepta po slotu)
                    j = i // 2 if len(data) >= 2 * len(todo) else i
                    slot = todo[j] if j < len(todo) else None
                if slot is None or slot["id"] in accepted:
                    continue
                design, issues = clean_concept(raw, slot, ctx)
                if design is None:
                    print(f"     ✗ [{slot['type']}] '{str(raw.get('title', '?'))[:55]}' odbijen: {'; '.join(issues)}")
                    feedback.append(f"[slot {slot['id']}] {'; '.join(issues)}")
                    continue
                accepted[slot["id"]] = design
                ctx["titles"].add(phrase_key(design["title"]))
                if design["text"]:
                    ctx["texts"].add(canon(design["text"]))
                    ctx["cores"].append((text_core(design["text"]), design["text"]))
                    RUN_TEXTS.append(design["text"])
                    avoid_texts.append(design["text"])
                avoid_titles.append(design["title"])
            feedback = [f for f in feedback if not any(f.startswith(f"[slot {k}]") for k in accepted)]
            print(f"  -> Pokušaj {attempt}: prihvaćeno {sum(s['id'] in accepted for s in group)}/{len(group)} koncepata.")
    return [accepted[s["id"]] for s in slots if s["id"] in accepted]


# ---------------------------------------------------------------------------
# 4) SLIKE
# ---------------------------------------------------------------------------
def fal_headers():
    return {"Authorization": f"Key {FAL_KEY}", "Content-Type": "application/json"}


def pick_chroma(design):
    """Boja pozadine koje NEMA na ptici: magenta (većina ptica), plava (roze ptice: flamingo, long-tailed tit...),
    zelena (ptice koje imaju i roze i plavo: bullfinch, jay, chaffinch). Skidanje po boji radi sa bilo kojom od njih."""
    _, chroma_bg, color_negative, _, _ = chroma_for(design["animal"])
    return chroma_bg, color_negative, None


def fal_text_to_image(design):
    """Z-Image Turbo u stilu brenda Feathered Gossip: slatka punačka ptica, debela tamnoplava kontura, ravne boje,
    TAČNE šare vrste; izolovano na jednobojnoj pozadini koja se posle skida po boji.
    Bez reči 'sticker'/'die-cut' u promptu: beli obrub nalepnice dodaje KOD (add_sticker_border), uvek isti i čist."""
    chroma_bg, color_negative, _ = pick_chroma(design)
    bird = design["animal"]
    marks = bird_info(bird)["marks"]
    design = dict(design, visual_scene=sanitize_anatomy(design["visual_scene"]))   # još jednom, za svaki slučaj
    text = design["text"]
    q = '"' if "'" in text else "'"
    perch = ("The bird stands directly ON a short simple brown branch (or on a prop from the scene); that is its only support. ")
    if text and design.get("style") == "oblačić":
        banner = (f"Speech bubble & Text: next to the bird's head there is ONE white speech bubble with a thick dark navy outline, "
                  f"its tail pointing at the bird's beak and touching the bird, containing bold dark navy rounded typography "
                  f"reading exactly {q}{text}{q}. This is the ONLY text in the image, spelled exactly like that, all letters "
                  f"inside the bubble. " + perch)
    elif text:
        banner = (f"Banner & Text: Positioned strictly at the very bottom, there is a horizontal ribbon banner filled with solid "
                  f"white or bright yellow with a thick dark navy outline, containing bold dark navy rounded typography reading "
                  f"exactly {q}{text}{q}. This is the ONLY text in the image, spelled exactly like that, all letters inside the "
                  f"banner. The bird's feet stand directly ON the top edge of the banner (the banner is its perch), or on a "
                  f"prop that rests on the banner. ")
    else:
        banner = "There is NO text, letters, numbers, speech bubble or banner anywhere. " + perch
    image_prompt = (
        "A standalone flat vector cartoon illustration for a t-shirt design. "
        f"Subject: ONE cute, chubby, round {bird} with the accurate colors and markings of the real species: {marks}. "
        f"Scene: {design['visual_scene']}. Friendly round dark eyes with a small white highlight and a clear funny expression; "
        "a birdwatcher must instantly recognise the species. "
        "Anatomy: a real bird body with exactly two feathered wings and two thin bird legs with bird feet; the bird has NO "
        "arms, NO hands and NO fingers and does not hold anything: props stand next to the bird, sit on its head, or hang "
        "on a strap around its neck. "
        "Style: flat vector illustration, simple rounded shapes, flat solid saturated colors, minimal shading, no texture, "
        "clean crisp sharp edges, no blur. "
        "Outline: the bird, every prop"
        + ((" and the speech bubble" if design.get("style") == "oblačić" else " and the banner") if text else "")
        + " MUST have a thick solid very dark navy (almost black) outline enclosing every single shape. "
        + banner
        + "Nothing else: no ground, no floor, no shadow, no puddle, no oval or blob under the feet, no circle, halo or shape "
        "behind the bird, no other birds, no people. "
        + f"Composition: centered, fully visible, the artwork is completely isolated on a {chroma_bg}."
    )
    negative_prompt = (
        f"{color_negative} white background, black background, transparent background, gradient background, "
        "scenery, sticker, sticker peel, die cut, white border, white outline, white edge, sticker border, badge, circle frame, "
        "circular frame, round emblem, border, frame, drop shadow, 3d render, photorealistic, photograph, glow, blurry edges, "
        "detailed feather texture, fur, anime eyes, arms, hands, human hands, fingers, thumbs, human arms, holding objects, "
        "wings used as hands, extra limbs, four limbs, extra legs, extra wings, two heads, multiple birds, "
        "wrong species colors, brush strokes, watermark, signature, messy edges, floating text, curved text, arched text, "
        "ground, floor, ground shadow, cast shadow, oval shadow, shadow under feet, puddle, dust cloud, background circle, "
        "backdrop, halo, spotlight, people, humans, person, crowd, "
        "misspelled text, extra words, cropped, cut off, beige, pastels, washed out colors"
    )
    r = http_request("POST", "https://fal.run/fal-ai/z-image/turbo", headers=fal_headers(),
                     json={"prompt": image_prompt, "negative_prompt": negative_prompt, "image_size": "square_hd"})
    url = r.json()["images"][0]["url"]
    content = http_request("GET", url).content
    return url, content


def fal_remove_background(image_url):
    r = http_request("POST", "https://fal.run/fal-ai/birefnet", headers=fal_headers(), json={"image_url": image_url})
    transparent_url = r.json()["image"]["url"]
    return http_request("GET", transparent_url).content


def check_design_text(img_bytes, expected, bird=None):
    """Gemini vision čita SAV tekst na slici: mora biti tačno traženi (ili nikakav, ako dizajn nema tekst).
    Ako je data ptica, proverava i njene šare (birderi primete pogrešnu vrstu). Greška API-ja = prolazi (ne blokira posao)."""
    try:
        fmt = (Image.open(BytesIO(img_bytes)).format or "PNG").upper()
        mime = "image/jpeg" if fmt in ("JPEG", "JPG") else "image/png"
        species = ""
        if bird:
            species = (f'\nThe bird should be a {bird} with these real markings: {bird_info(bird)["marks"]}. '
                       'It is a simplified cute cartoon: missing small details, a small or simple beak, cartoon proportions '
                       'and slightly different shades are FINE. "species_ok" is false ONLY if a birdwatcher would name a '
                       'DIFFERENT species (clearly wrong main body colors or the signature marking is missing).')
        prompt = ('Look at this sticker illustration (a cut-out shown on a plain light grey background). Read ALL text '
                  'visible in the image EXACTLY as it is drawn, letter by letter. Do NOT correct spelling and do NOT fill in '
                  'missing or broken letters: if a letter is missing, merged or malformed, write it the way you actually '
                  'see it.' + species + '\n'
                  'Ignore the plain grey background itself.\n'
                  'Return ONLY JSON: {"text": "<all text you read, or empty>", '
                  + ('"species_ok": true/false, ' if bird else '')
                  + '"major_defect": true/false (true if the bird has ARMS or HANDS or fingers in addition to or instead of '
                  'its wings - a bird may only have two wings and two legs -, or extra heads, legs, wings or eyes, merged '
                  'bodies, a cropped subject, unreadable letters, or the same prop drawn twice such as two pairs of '
                  'binoculars), '
                  '"extra_objects": true/false (true ONLY if there is a clearly visible flat oval shadow, puddle, grass or ground '
                  'patch or blob under the feet that is not a branch, banner or prop, a big circle or shape behind the bird, more than '
                  'one bird, or any person), '
                  '"wings": <how many wings the bird has, count carefully: a raised wing that looks like a hand counts as a '
                  'wing>, "legs": <how many legs the bird has>, '
                  '"defect": "<short description or empty>"}')
        txt = gemini(prompt, json_mode=True, image=(img_bytes, mime),
                     validator=lambda t: isinstance(extract_json(t), dict), label="provera slike")
        data = extract_json(txt)
        read = canon(data.get("text", data.get("banner_text", "")))
        if expected:
            ok = read == canon(expected)        # tačno slovo po slovo: "BRAAN" umesto "BRAIN" mora da padne
        else:
            ok = len(read) <= 2
        if bird and data.get("species_ok") is False:
            return False, f"šare ne odgovaraju vrsti {bird}: {data.get('defect', '')}".strip()
        if bird and data.get("extra_objects") is True:
            return False, f"senka/pozadinski oblik/više ptica: {data.get('defect', '')}".strip()
        try:
            wings, legs = int(data.get("wings") or 0), int(data.get("legs") or 0)
        except (TypeError, ValueError):
            wings, legs = 0, 0
        if bird and (wings > 2 or legs > 2):
            return False, f"ptica ima {wings} krila i {legs} noge (sme najviše 2 i 2)"
        if not ok or data.get("major_defect") is True:
            return False, f"očekivano '{expected or '(bez teksta)'}', pročitano '{data.get('text', '')}' {data.get('defect', '')}".strip()
        return True, ""
    except Exception as e:
        print(f"    (provera teksta preskočena: {redact(e)[:100]})")
        return True, "Gemini provera nije uspela, pogledaj tekst i pticu"


def chroma_alpha(rgb_img):
    """Skida jednobojnu pozadinu PO BOJI (magenta/plava koju je generator nacrtao). Za razliku od BiRefNet-a ne "misli"
    šta je glavni objekat, pa ne briše lentu sa tekstom ispod životinje.
    Briše se SAMO pozadina povezana sa ivicom slike (+ zatvoreni džepovi čiste pozadinske boje, npr. između ručki),
    a sve unutar dizajna ostaje 100% neprozirno: tamno crveno/braon krzno više ne postaje providno ni crne tačke.
    Vraća (alpha, pozadina_je_jednobojna)."""
    rgb = rgb_img.convert("RGB")
    a = np.asarray(rgb).astype(np.int32)
    h, w, _ = a.shape
    b = max(2, min(h, w) // 100)
    border = np.concatenate([a[:b].reshape(-1, 3), a[-b:].reshape(-1, 3), a[:, :b].reshape(-1, 3), a[:, -b:].reshape(-1, 3)])
    bg = np.median(border, axis=0)
    spread = float(np.percentile(np.sqrt(((border - bg) ** 2).sum(1)), 90))
    t1 = min(70.0, max(35.0, spread + 15))        # do ove udaljenosti od boje pozadine piksel MOŽE biti pozadina
    t_strict = min(45.0, max(20.0, spread + 8))   # skoro tačno boja pozadine (zatvoreni džepovi pozadine)
    d = np.sqrt(((a - bg) ** 2).sum(2))

    # "Senka" ispod nogu: generator ume da nacrta tamniju/svetliju elipsu U BOJI POZADINE (tamno roze na magenti).
    # Takvi pikseli su predaleko od tačne boje pozadine, pa ih uključujemo kao pozadinu ako su POVEZANI sa njom.
    # Dizajn po pravilu nema tu boju (prompt + zamena boja u sceni), pa ovo ne dira pticu.
    def flood(base):
        cand = Image.fromarray((base * 255).astype(np.uint8), "L").copy()   # .copy(): u Pillow 12 je slika iz numpy-ja
                                                                            # samo-za-čitanje i floodfill tiho ne radi
        for x, y in ([(x, 0) for x in range(0, w, 4)] + [(x, h - 1) for x in range(0, w, 4)]
                     + [(0, y) for y in range(0, h, 4)] + [(w - 1, y) for y in range(0, h, 4)]):
            if cand.getpixel((x, y)) == 255:
                ImageDraw.floodfill(cand, (x, y), 128)            # pozadina povezana sa ivicom slike
        return (np.asarray(cand) == 128) | (d < t_strict)

    basic = flood(d < t1)                                         # kao stari bot: samo boja pozadine
    bgmask = basic
    family = chroma_family(a, bg)
    if family.sum() > 0.002 * h * w:
        base = (d < t1) | family
        # Senka često ima tanku tamnu konturu ili tačkice, pa je "zatvorena" i flood do nje ne stiže: u zoni oko senke
        # sve što je tanje od ~5 px računamo kao pozadinu (konture ptice su mnogo deblje i ostaju).
        zone = np.asarray(Image.fromarray((family * 255).astype(np.uint8), "L").filter(ImageFilter.MaxFilter(21))) > 0
        solid = Image.fromarray(((~base) * 255).astype(np.uint8), "L")
        opened = np.asarray(solid.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.MaxFilter(5))) > 0
        base = base | (zone & ~base & ~opened)
        shadowless = flood(base)
        tinted = chroma_family(a, bg, margin=20)                  # roze obod senke uz pozadinu (2 sloja)
        for _ in range(2):
            near_bg = np.asarray(Image.fromarray((shadowless * 255).astype(np.uint8), "L").filter(ImageFilter.MaxFilter(5))) > 0
            shadowless = shadowless | (zone & tinted & near_bg)
        # Osigurač: senka je mala (do ~5% slike) i nikad ne pravi rupu UNUTAR ptice. Ako je brisanje veće ili je
        # napravilo rupu (npr. pojelo stomak), vraća se staro skidanje samo po boji pozadine.
        extra = float((shadowless & ~basic).sum()) / (h * w)
        new_holes = interior_holes(shadowless) - interior_holes(basic)
        if extra <= 0.05 and new_holes <= 0.005:
            bgmask = shadowless
        else:
            print(f"    (senka se ne briše: brisanje {extra:.1%} slike / nova rupa {new_holes:.1%}, čuvam pticu celu)")

    # Zatvoreni džepovi pozadine (npr. između nogu, stomaka i grane) nisu povezani sa ivicom slike, pa ih flood ne
    # vidi. Ako su jasno u boji pozadine i veći od tačkice, brišu se (dizajn po pravilu nema tu boju).
    if family.sum() > 0:
        pocket = (family | (d < t1)) & ~bgmask
        pocket = np.asarray(Image.fromarray((pocket * 255).astype(np.uint8), "L")
                            .filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))) > 0
        if 0 < pocket.sum() <= 0.03 * h * w:
            bgmask = bgmask | pocket

    alpha = np.where(bgmask, 0, 255).astype(np.float32)
    # glatka ivica samo u uskom pojasu oko pozadine (2-3 px), unutrašnjost dizajna ostaje puna
    near = np.asarray(Image.fromarray((bgmask * 255).astype(np.uint8), "L").filter(ImageFilter.MaxFilter(5))) > 0
    edge = near & ~bgmask
    alpha[edge] = np.clip((d[edge] - t_strict) / (t1 + 40 - t_strict), 0, 1) * 255
    return Image.fromarray(alpha.astype(np.uint8), "L"), spread < 60


def is_magenta(r, g, b):
    """Magenta pozadina, uključujući jarko roze (247,0,146) koju je stari prag b > 150 propuštao. Crvena nije magenta."""
    return r > 150 and g < 110 and b > 110 and b > 0.5 * r


def chroma_family(a, bg, margin=50):
    """Pikseli iste NIJANSE kao pozadina, bilo koje svetline (tamno/svetlo roze na magenti, tamnoplavo na plavoj...).
    margin: koliko jače mora biti boja pozadine od ostalih kanala (manje = hvata i blede, isprane nijanse)."""
    # Samo ZASIĆENE nijanse: beo stomak koji je od pozadine dobio blagi roze odsjaj (npr. 250,190,245) NIJE senka.
    # (Bez ovoga je flood ulazio kroz senku u beo stomak junca i brisao ga.)
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    br, bgr, bb = (float(v) for v in bg)
    if is_magenta(br, bgr, bb):                                  # magenta i jarko roze (247,0,146)
        # R i B moraju biti slični (prava magenta/ljubičasta senka). Crvena (217,15,67) nije senka, i ranije je to
        # jelo vrh krune kardinala.
        balanced = np.minimum(R, B) > (0.55 if margin >= 40 else 0.45) * np.maximum(R, B)
        return (np.minimum(R, B) - G > margin) & (G < 140) & (np.maximum(R, B) > 110) & balanced
    if bb > 150 and br < 110 and bgr < 160:                      # plava
        return ((B - np.maximum(R, G) > margin + 20) & (B > 90) & (np.minimum(R, G) < 140)) | _hue_family(a, bg, margin)
    if bgr > 150 and br < 110 and bb < 160:                      # zelena (generator je često crta kao "mint" zelenu)
        return ((G - np.maximum(R, B) > margin + 20) & (G > 90) & (np.minimum(R, B) < 140)) | _hue_family(a, bg, margin)
    return np.zeros(R.shape, dtype=bool)


def _hue_family(a, bg, margin):
    """Ista NIJANSA kao pozadina (±28°, a za blede obode ±40°), jako zasićena i ne tamna. Hvata zelenu senku
    (65,188,115) na zelenoj pozadini koju je strogo pravilo propuštalo. Tamnoplava kontura (28,35,51) je pretamna i ostaje."""
    af = a.astype(np.float32)
    mx, mn = af.max(2), af.min(2)
    c = mx - mn + 1e-6
    R, G, B = af[..., 0], af[..., 1], af[..., 2]
    hue = np.where(mx == R, ((G - B) / c) % 6, np.where(mx == G, (B - R) / c + 2, (R - G) / c + 4)) * 60
    bgf = np.asarray(bg, dtype=np.float32)
    bmx, bmn = float(bgf.max()), float(bgf.min())
    bc = bmx - bmn + 1e-6
    br, bgr, bb = (float(v) for v in bgf)
    bh = (((bgr - bb) / bc) % 6 if bmx == br else ((bb - br) / bc + 2 if bmx == bgr else (br - bgr) / bc + 4)) * 60
    dh = np.abs(hue - bh)
    dh = np.minimum(dh, 360 - dh)
    loose = margin < 40
    return (dh < (40 if loose else 28)) & (c / (mx + 1e-6) > (0.30 if loose else 0.42)) & (mx > 100)


def interior_holes(bgmask, size=384):
    """Udeo providnih piksela koji su potpuno okruženi dizajnom (rupa u stomaku, a ne pozadina oko ptice)."""
    m = Image.fromarray((bgmask * 255).astype(np.uint8), "L").resize((size, size), Image.Resampling.NEAREST).copy()
    for x, y in ([(x, 0) for x in range(size)] + [(x, size - 1) for x in range(size)]
                 + [(0, y) for y in range(size)] + [(size - 1, y) for y in range(size)]):
        if m.getpixel((x, y)) == 255:
            ImageDraw.floodfill(m, (x, y), 128)
    arr = np.asarray(m)
    return float((arr == 255).sum()) / (size * size)


def despill(rgba, kind, band=4):
    """Ivica dizajna je pomešana sa pozadinom (žuta + zelena = limeta oko naočara, roze obod na magenti).
    U uskom pojasu uz providno uklanja višak boje pozadine; unutrašnjost dizajna se ne dira."""
    a = np.asarray(rgba).astype(np.int32)
    alpha = a[..., 3]
    clear = Image.fromarray(((alpha < 10) * 255).astype(np.uint8), "L")
    zone = (np.asarray(clear.filter(ImageFilter.MaxFilter(2 * band + 1))) > 0) & (alpha >= 10)
    if not zone.any():
        return rgba
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    out = a.copy()
    if kind == "green":
        spill = np.clip(G - np.maximum(R, B), 0, None)
        out[..., 1] = np.where(zone, G - spill, G)
    elif kind == "blue":
        spill = np.clip(B - np.maximum(R, G), 0, None)
        out[..., 2] = np.where(zone, B - spill, B)
    elif kind == "magenta":
        spill = np.clip(np.minimum(R, B) - G, 0, None)
        out[..., 0] = np.where(zone, R - spill, R)
        out[..., 2] = np.where(zone, B - spill, B)
    else:
        return rgba
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGBA")


def border_color(img):
    """Boja pozadine: medijana piksela uz ivicu slike."""
    a = np.asarray(img.convert("RGB")).astype(np.int32)
    b = max(2, min(a.shape[:2]) // 100)
    return np.median(np.concatenate([a[:b].reshape(-1, 3), a[-b:].reshape(-1, 3), a[:, :b].reshape(-1, 3),
                                     a[:, -b:].reshape(-1, 3)]), axis=0)


def chroma_kind(original):
    a = np.asarray(original.convert("RGB")).astype(np.int32)
    b = max(2, min(a.shape[:2]) // 100)
    border = np.concatenate([a[:b].reshape(-1, 3), a[-b:].reshape(-1, 3), a[:, :b].reshape(-1, 3), a[:, -b:].reshape(-1, 3)])
    r, g, bl = np.median(border, axis=0)
    if is_magenta(r, g, bl):
        return "magenta"
    if bl > 150 and r < 110 and g < 160:
        return "blue"
    if g > 150 and r < 110 and bl < 160:
        return "green"
    return None


def inner_panel(rgb_img, alpha):
    """Pun obojen pravougaonik iza dizajna: okvir (l, t, r, b) malo unutar njegovih ivica, ili None ako ga nema."""
    w, h = rgb_img.size
    al = np.asarray(alpha) > 128
    cols, rows = np.where(al.mean(0) > 0.5)[0], np.where(al.mean(1) > 0.4)[0]
    if not len(cols) or not len(rows):
        return None
    m = max(4, min(w, h) // 80)                                  # malo unutra, preko zamućene ivice pravougaonika
    l, t, r, b = int(cols[0]) + m, int(rows[0]) + m, int(cols[-1]) + 1 - m, int(rows[-1]) + 1 - m
    if r - l < 20 or b - t < 20 or (r - l) * (b - t) < 0.25 * w * h:
        return None
    a = np.asarray(rgb_img.convert("RGB")).astype(np.int32)[t:b, l:r]
    o = al[t:b, l:r]
    ring = np.concatenate([a[:3].reshape(-1, 3), a[-3:].reshape(-1, 3), a[:, :3].reshape(-1, 3), a[:, -3:].reshape(-1, 3)])
    solid = np.concatenate([o[:3].ravel(), o[-3:].ravel(), o[:, :3].ravel(), o[:, -3:].ravel()])
    color = np.median(ring, axis=0)
    same = np.sqrt(((ring - color) ** 2).sum(1)) < 45
    if solid.mean() > 0.90 and same.mean() > 0.85 and color.max() - color.min() > 100:
        return l, t, r, b
    return None


def drop_panel(rgb_img):
    """Generator ume da nacrta dizajn na obojenom pravougaoniku UNUTAR pozadine druge boje. Skidanje po boji kreće od
    ivice slike, pa bi pravougaonik ostao ceo iza dizajna. Ovde se slika iseče na unutrašnjost pravougaonika, pa njegova
    boja postaje pozadina. Traži se na umanjenoj slici (brzo). Slika bez pravougaonika se vraća nepromenjena."""
    for _ in range(3):
        k = max(1, max(rgb_img.size) // 700)
        small = rgb_img.convert("RGB").resize((max(1, rgb_img.width // k), max(1, rgb_img.height // k)), Image.Resampling.BOX)
        box = inner_panel(small, chroma_alpha(small)[0])
        if not box:
            return rgb_img
        sx, sy = rgb_img.width / small.width, rgb_img.height / small.height
        rgb_img = rgb_img.crop((round(box[0] * sx), round(box[1] * sy), round(box[2] * sx), round(box[3] * sy)))
        print("    (obojen pravougaonik iza dizajna: skidam i njega)")
    raise RuntimeError("obojen pravougaonik iza dizajna nije mogao da se skine")


def remove_background(original_bytes, url):
    """1) skidanje po boji (glavno); 2) BiRefNet samo ako pozadina nije čista (onda se dva rezultata SPAJAJU,
    pa nijedan ne može da obriše deo dizajna koji je drugi zadržao). Na kraju se sa ivice skida odsjaj pozadine."""
    original = Image.open(BytesIO(original_bytes)).convert("RGB")
    if np is not None:
        inner = drop_panel(original)
        if inner is not original:                                # BiRefNet radi na celoj slici, pa se ovde ne meša
            alpha, clean = chroma_alpha(inner)
            if not clean:
                raise RuntimeError("pozadina iza dizajna nije jednobojna")
            out = inner.convert("RGBA")
            out.putalpha(alpha)
            return despill(out, chroma_kind(inner)), "boja (bez pravougaonika)"
        alpha, clean = chroma_alpha(original)
        if clean:
            out = original.convert("RGBA")
            out.putalpha(alpha)
            return despill(out, chroma_kind(original)), "boja"
    birefnet = Image.open(BytesIO(fal_remove_background(url))).convert("RGBA")
    if np is None:
        return birefnet, "birefnet"
    b_alpha = birefnet.getchannel("A").resize(original.size, Image.Resampling.LANCZOS)
    out = original.convert("RGBA")
    out.putalpha(ImageChops.lighter(alpha, b_alpha))
    return despill(out, chroma_kind(original)), "boja+birefnet"


def _is_ornament(n, box, total):
    """Mali odvojen deo je UKRAS (tačkica, zvezdica, srce, nota) ako nije premali, i ako je pun oblik (ne crtica
    ni razbacan trag). Ostalo je mrlja. n: broj piksela, box: (x0, y0, x1, y1), total: površina celog dizajna."""
    bw, bh = box[2] - box[0], box[3] - box[1]
    return n >= max(12, 0.00012 * total) and max(bw, bh) <= 5 * min(bw, bh) and n >= 0.30 * bw * bh


def split_pieces(img, bg=None, size=1000):
    """Briše sitne mrlje, a čuva male ukrase (npr. zlatne tačkice oko meseca). Vraća (slika, broj_većih_delova).
    Ranije se brisalo sve ispod 0,4% površine, i to grubom maskom koja je oko obrisanog dela ostavljala bled trag.
    bg: boja skinute pozadine; mali deo slične boje je ostatak pozadine, a ne ukras."""
    if np is None:
        return img, 1
    alpha = img.getchannel("A")
    k = min(1.0, size / max(img.size))
    w, h = max(1, round(img.width * k)), max(1, round(img.height * k))
    mask = np.asarray(alpha.resize((w, h), Image.Resampling.BOX)) > 100
    comps, labels = _components(mask)
    if not comps:
        return img, 0
    colors = np.asarray(img.convert("RGB").resize((w, h), Image.Resampling.BOX)).astype(np.int32)
    total = sum(c[4] for c in comps)
    keep = np.zeros(len(comps) + 1, dtype=bool)
    pieces = 0
    for x0, y0, x1, y1, n, _, _, lab in comps:
        if n >= 0.004 * total:
            keep[lab] = True
            pieces += 1
            continue
        px = colors[y0:y1, x0:x1][labels[y0:y1, x0:x1] == lab]
        near_bg = bg is not None and np.sqrt(((np.median(px, axis=0) - np.asarray(bg)) ** 2).sum()) < 110
        keep[lab] = not near_bg and _is_ornament(n, (x0, y0, x1, y1), total)
    # Ostaje samo ono što je uz sačuvane delove (sa malo prostora za meku ivicu), pa od mrlja ne ostaje ni trag
    near = Image.fromarray((keep[labels] * 255).astype(np.uint8), "L").filter(ImageFilter.MaxFilter(5))
    near = near.resize(img.size, Image.Resampling.NEAREST)
    drop = Image.fromarray(((labels > 0) & ~keep[labels]).astype(np.uint8) * 255, "L").resize(img.size, Image.Resampling.NEAREST)
    out = img.copy()
    zero = Image.new("L", img.size, 0)
    out.putalpha(Image.composite(zero, Image.composite(alpha, zero, near), drop))
    return out, pieces


# LUT: alpha < 100 -> 0, > 155 -> 255, između glatki prelaz (antialiasing umesto tvrdog praga)
_ALPHA_LUT = [0] * 100 + [round((i - 100) * 255 / 55) for i in range(100, 155)] + [255] * 101


def add_sticker_border(img, frac=0.022):
    """Beli obrub nalepnice oko celog dizajna, kao na avataru i coveru shopa (uvek iste debljine i čist,
    za razliku od obruba koji crta generator). Radi na radnoj rezoluciji (~1024 px), pre uvećanja na TARGET_SIZE."""
    img = img.convert("RGBA")
    w, h = img.size
    width = max(4, round(max(w, h) * frac))                    # željena debljina obruba u pikselima
    blur = max(2, round(width / 1.86))                         # zamućenje + prag ~= okrugla dilatacija za 'width'
    pad = width + 2 * blur
    canvas = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    canvas.paste(img, (pad, pad))
    shape = canvas.getchannel("A").point(lambda p: 255 if p > 100 else 0)
    grown = shape.filter(ImageFilter.GaussianBlur(blur)).point(lambda p: 255 if p > 8 else 0)
    smooth = grown.filter(ImageFilter.GaussianBlur(1.2)).point(_ALPHA_LUT)
    white = Image.new("RGBA", canvas.size, (255, 255, 255, 255))
    white.putalpha(smooth)
    return Image.alpha_composite(white, canvas)


def bleed_edge(rgb, full, fallback):
    """Boju punih piksela (full = 255) širi nekoliko piksela napolje, ispod poluprovidne ivice."""
    if np is None:
        return Image.composite(rgb, Image.new("RGB", rgb.size, fallback), full)
    black = Image.new("RGB", rgb.size, (0, 0, 0))
    src, cover = Image.composite(rgb, black, full), full
    out = Image.composite(rgb, Image.new("RGB", rgb.size, fallback), full)
    todo = full.point(lambda p: 255 - p)
    for radius in (8, 3, 1):                                     # od daljeg ka bližem: najbliža boja ima prednost
        c = np.asarray(cover.filter(ImageFilter.BoxBlur(radius))).astype(np.float32)
        v = np.asarray(src.filter(ImageFilter.BoxBlur(radius))).astype(np.float32)
        ok = (c >= 12) & (np.asarray(todo) > 0)
        o = np.asarray(out).copy()
        o[ok] = np.clip(v[ok] * 255.0 / c[ok][:, None], 0, 255).astype(np.uint8)
        out = Image.fromarray(o, "RGB")
    return out


def to_canvas(img, size, edge_rgb=(0, 0, 0)):
    """Transparentna RGBA slika -> centrirano na platno size x size, glatke ivice, bez obojenog oboda od pozadine.
    Poluprovidni ivični pikseli dobijaju boju susednog punog dela (belo uz bela slova, tamno uz konturu). Ranije su
    svi bili crni, pa je oko belog obruba slova ostajala tanka tamna linija. edge_rgb: samo gde u blizini nema boje."""
    img = img.convert("RGBA")
    r, g, b, a = img.split()
    a = a.filter(ImageFilter.MinFilter(3))                       # 1px erozija: skida ostatak pozadine
    full = a.point(lambda p: 255 if p >= 250 else 0)
    rgb = bleed_edge(Image.merge("RGB", (r, g, b)), full, edge_rgb)
    bbox = a.point(lambda p: 255 if p > 40 else 0).getbbox()
    if bbox:
        rgb, a = rgb.crop(bbox), a.crop(bbox)

    ratio = min(size / rgb.width, size / rgb.height)
    new_w, new_h = max(1, int(rgb.width * ratio)), max(1, int(rgb.height * ratio))
    rgb = rgb.resize((new_w, new_h), Image.Resampling.LANCZOS)
    a = a.resize((new_w, new_h), Image.Resampling.LANCZOS).point(_ALPHA_LUT)
    art = Image.merge("RGBA", (*rgb.split(), a))
    del rgb, a

    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(art, ((size - new_w) // 2, (size - new_h) // 2))
    return canvas


def make_design_image(design, out_path):
    """Generiše -> skida pozadinu -> JEDNA Gemini provera GOTOVOG izreza (tekst, vrsta, ruke, senka koja je ostala).
    Ranije su bile dve provere po pokušaju, a prva je odbijala i roze senke koje kod ionako sam briše."""
    note = ""
    t_start = time.time()
    for attempt in range(1, IMAGE_ATTEMPTS + 1):
        try:
            url, original = fal_text_to_image(design)
            transparent, method = remove_background(original, url)
            transparent, pieces = split_pieces(
                transparent, None if np is None else border_color(drop_panel(Image.open(BytesIO(original)))))
            ok, note = (True, "")
            if VERIFY_IMAGE_TEXT:
                preview = Image.new("RGB", transparent.size, (175, 175, 175))      # svetlosiva: vide se i tamne senke
                preview.paste(transparent, (0, 0), transparent)
                buf = BytesIO()
                preview.save(buf, "PNG")
                ok, note = check_design_text(buf.getvalue(), design["text"], design["animal"])
                if not ok and attempt < IMAGE_ATTEMPTS:
                    print(f"    ⟳ Nije u redu ({note}). Pokušaj {attempt + 1}/{IMAGE_ATTEMPTS}...")
                    continue
                if not ok and not KEEP_FLAGGED:
                    raise RuntimeError(f"ni posle {IMAGE_ATTEMPTS} pokušaja nije dobra, ne šaljem je: {note}")
            if STICKER_BORDER:
                transparent = add_sticker_border(transparent)
            canvas = to_canvas(transparent, TARGET_SIZE, edge_rgb=(255, 255, 255) if STICKER_BORDER else (0, 0, 0))
            canvas.save(out_path, "PNG", compress_level=6)
            del canvas, transparent
            size_mb = os.path.getsize(out_path) / 1024 / 1024
            if size_mb > 45:
                print(f"    ⚠ Fajl je {size_mb:.0f} MB; Telegram limit je 50 MB.")
            print(f"    ✓ gotovo za {time.time() - t_start:.0f} s (pokušaj {attempt}, pozadina: {method})")
            return {"needs_review": bool(note), "review_note": note}
        except Exception as e:
            print(f"    ✗ Slika, pokušaj {attempt}/{IMAGE_ATTEMPTS}: {redact(e)[:200]}")
            if "ne šaljem je" in str(e):
                break
            time.sleep(3)
    raise RuntimeError("slika nije uspela ni posle svih pokušaja")


# ---------------------------------------------------------------------------
# 4b) SLIKE: MUSE IMAGE 2 - svi dizajni jedne ptice na JEDNOJ slici (2x2)
#     slika (Magnific ili Fal) -> sečenje po ćelijama -> Gemini provera (tekst, šare, krila/noge)
#     -> AI uvećanje (Recraft / SeedVR2) -> skidanje pozadine po boji -> 8000 px
# ---------------------------------------------------------------------------
CHROMA_HEX = {"magenta": "#FF00FF", "blue": "#0044FF", "green": "#00B140"}
CHROMA_NAME = {"magenta": "hot magenta", "blue": "bright blue", "green": "chroma-key green"}
CHROMA_AVOID = {"magenta": "pink, magenta or purple", "blue": "blue, cyan or teal", "green": "green"}
CHROMA_RGB = {"magenta": (255, 0, 255), "blue": (0, 68, 255), "green": (0, 177, 64)}
# broj dizajna -> (kolone, redovi, širina, visina, pozicije). Muse Image 2 ide najviše do ~4,6 MP (2144x2144).
SHEET_LAYOUTS = {
    4: (2, 2, 2144, 2144, ["Top left", "Top right", "Bottom left", "Bottom right"]),
    3: (2, 2, 2144, 2144, ["Top left", "Top right", "Bottom left"]),
    2: (2, 1, 3024, 1520, ["Left half", "Right half"]),
    1: (1, 1, 2144, 2144, ["Center"]),
}
_COUNT_WORDS = {1: "ONE", 2: "TWO", 3: "THREE", 4: "FOUR"}
IMAGE_LOG = {"magnific": 0, "fal": 0, "magnific_off": None, "upscaled": 0, "upscale_failed": 0}


def build_sheet_prompt(designs, bird):
    """Prompt za jednu sliku sa 1-4 dizajna iste ptice (format koji je prošao probe: tačan tekst, dva krila)."""
    cid = chroma_for(bird)[0]
    cols, rows, w, h, positions = SHEET_LAYOUTS[len(designs)]
    bg = (f"a plain flat solid {CHROMA_NAME[cid]} background ({CHROMA_HEX[cid]}), the same color everywhere, "
          f"no gradient, no texture")
    n = len(designs)
    if n == 1:
        layout = f"ONE funny cartoon illustration of a {bird}, centered with wide empty space around it, on {bg}."
    else:
        grid, cell = ("2x2 grid", "quarter") if rows == 2 else ("row, side by side", "half")
        layout = (f"One image with {_COUNT_WORDS[n]} separate funny cartoon illustrations of a {bird}, arranged in a {grid} "
                  f"on {bg}. Each illustration sits fully inside its own {cell} of the image, with wide empty space between "
                  f"them. Nothing crosses the middle lines and the illustrations never touch.")
        if n == 3:
            layout += " The bottom right quarter stays completely empty: only the background color."
    bird_line = (f"The {bird} in every illustration: chubby and expressive, with the accurate colors and markings of the "
                 f"real species: {bird_info(bird)['marks']}. Strict anatomy: exactly two wings and two legs, drawn still, with "
                 f"no motion lines and no motion blur. It never holds anything with its wings or feet. No arms, no hands. "
                 f"Nothing in the illustrations is {CHROMA_AVOID[cid]}.")
    parts = []
    for pos, d in zip(positions, designs):
        scene = sanitize_anatomy(d["visual_scene"]).rstrip(". ")
        if d["text"]:
            where = "below it" if d["type"] == "character" else "arched above it"
            parts.append(f'{pos}: {scene}. Text {where}: "{d["text"]}".')
        else:
            parts.append(f"{pos}: {scene}. No text in this illustration.")
    text_rule = ("Text: bold hand-lettered black uppercase letters, each letter with its own medium white stroke that "
                 "closely follows the shape of the letter. No white shape, box or banner behind the text. Spell every word "
                 "exactly as written. No other words anywhere in the image.")
    style = ("Style: cute, chubby, very expressive characters, dark outlines, rich detail, soft cel shading, clean "
             "illustration look. Each illustration forms one compact shape with its text close to it. The only white "
             "outline in the image is the stroke on the letters: no white border or sticker outline around the "
             "illustrations, no colored panel, card or rectangle behind them, no frame, no ground, no shadow under the characters, no background scenery.")
    prompt = "\n\n".join([layout, bird_line, "\n".join(parts), text_rule, style])
    return prompt, (cols, rows, w, h)


class MagnificUnavailable(Exception):
    pass


def _magnific_urls(data):
    out = []
    for g in (data.get("generated") or []) if isinstance(data, dict) else []:
        if isinstance(g, str):
            out.append(g)
        elif isinstance(g, dict):
            out.append(g.get("url") or g.get("image_url") or g.get("image") or "")
    return [u for u in out if isinstance(u, str) and u.startswith("http")]


def magnific_generate(prompt, w, h):
    """Muse Image 2 preko Magnific API-ja (tvoji krediti). Magnific ga u dokumentaciji još ne navodi, pa se proba
    opšti poziv sa imenom modela; sve što nije jasan zadatak sa slikom znači 'ne radi' -> prelazak na Fal."""
    base = "https://api.magnific.com/v1/ai/text-to-image"
    headers = {"x-magnific-api-key": MAGNIFIC_API_KEY, "Content-Type": "application/json"}
    body = {"model": MAGNIFIC_MODEL, "prompt": prompt, "resolution": "2k",
            "aspect_ratio": "square_1_1" if w == h else "horizontal_2_1"}
    try:
        r = requests.post(base, headers=headers, json=body, timeout=120)
    except requests.exceptions.RequestException as e:
        raise MagnificUnavailable(f"veza: {redact(e)[:150]}")
    if r.status_code != 200:
        raise MagnificUnavailable(f"HTTP {r.status_code}: {redact(r.text)[:220]}")
    try:
        js = r.json()
    except ValueError:
        raise MagnificUnavailable(f"odgovor nije JSON: {redact(r.text)[:150]}")
    data = js.get("data", js) if isinstance(js, dict) else js
    if isinstance(data, list) or not isinstance(data, dict):
        raise MagnificUnavailable("Magnific je vratio staru 'Classic' sliku: model muse-image-2 nije prihvaćen")
    task = data.get("task_id") or data.get("id")
    deadline = time.time() + 300
    while True:
        urls = _magnific_urls(data)
        status = str(data.get("status", "")).upper()
        if urls and status in ("", "COMPLETED", "SUCCESS", "DONE"):
            return http_request("GET", urls[0]).content
        if status in ("FAILED", "ERROR", "CANCELLED", "CANCELED"):
            raise MagnificUnavailable(f"zadatak nije uspeo: {redact(str(data))[:200]}")
        if not task:
            raise MagnificUnavailable(f"neočekivan odgovor: {redact(str(js))[:200]}")
        if time.time() > deadline:
            raise MagnificUnavailable("slika nije gotova ni posle 5 minuta")
        time.sleep(5)
        try:
            g = requests.get(f"{base}/{task}", headers=headers, timeout=60)
        except requests.exceptions.RequestException as e:
            raise MagnificUnavailable(f"provera zadatka: {redact(e)[:150]}")
        if g.status_code != 200:
            raise MagnificUnavailable(f"provera zadatka HTTP {g.status_code}: {redact(g.text)[:200]}")
        js = g.json()
        data = js.get("data", js) if isinstance(js, dict) else {}


def fal_muse_generate(prompt, w, h):
    r = http_request("POST", f"https://fal.run/{FAL_MUSE_ENDPOINT}", headers=fal_headers(), timeout=300, retries=2,
                     json={"prompt": prompt, "image_size": {"width": w, "height": h}, "output_format": "png",
                           "num_images": 1})
    return http_request("GET", r.json()["images"][0]["url"]).content


def generate_sheet(prompt, w, h):
    """Vraća (bajtovi_slike, 'Magnific'|'Fal'). Magnific se proba dok prvi put ne odbije, posle toga samo Fal."""
    if USE_MAGNIFIC and MAGNIFIC_API_KEY and not IMAGE_LOG["magnific_off"]:
        try:
            content = magnific_generate(prompt, w, h)
            IMAGE_LOG["magnific"] += 1
            return content, "Magnific"
        except MagnificUnavailable as e:
            IMAGE_LOG["magnific_off"] = str(e)[:200]
            print(f"  ⚠ Magnific ne daje {MAGNIFIC_MODEL} ({IMAGE_LOG['magnific_off']}) -> slike idu preko Fal-a")
    content = fal_muse_generate(prompt, w, h)
    IMAGE_LOG["fal"] += 1
    return content, "Fal"


def _components(mask):
    """Povezani delovi bele maske (mali numpy niz): lista (x0, y0, x1, y1, broj_piksela, cx, cy, oznaka) + mapa oznaka."""
    h, w = mask.shape
    flat = mask.ravel()
    labels = np.zeros(h * w, dtype=np.int32)
    comps, current = [], 0
    for start in np.flatnonzero(flat):
        if labels[start]:
            continue
        current += 1
        labels[start] = current
        stack, xs, ys = [start], [], []
        while stack:
            i = stack.pop()
            y, x = divmod(i, w)
            xs.append(x)
            ys.append(y)
            for j, ok in ((i - 1, x > 0), (i + 1, x < w - 1), (i - w, y > 0), (i + w, y < h - 1)):
                if ok and flat[j] and not labels[j]:
                    labels[j] = current
                    stack.append(j)
        comps.append((min(xs), min(ys), max(xs) + 1, max(ys) + 1, len(xs), sum(xs) / len(xs), sum(ys) / len(ys), current))
    return comps, labels.reshape(h, w)


def split_sheet(sheet, cols, rows, count):
    """Seče sliku na dizajne po ćelijama mreže (svaki deo crteža ide ćeliji u kojoj mu je centar). Delovi susednog
    dizajna koji upadnu u isečak boje se u boju pozadine. Vraća listu [(RGB isečak | None, napomena)] po poziciji."""
    rgb = sheet.convert("RGB")
    W, H = rgb.size
    alpha, _ = chroma_alpha(rgb)
    scale = max(1, max(W, H) // 512)
    small = alpha.resize((W // scale, H // scale), Image.Resampling.BOX).point(lambda p: 255 if p > 60 else 0)
    # blago "podebljanje" spaja slova u reči i tekst sa crtežom (razmak između dizajna je mnogo veći)
    mask = np.asarray(small.filter(ImageFilter.MaxFilter(7))) > 0
    comps, labels = _components(mask)
    min_px = 0.0002 * mask.size                                  # sitne mrlje se ne računaju (tačkice i zvezdice da)
    cell_w, cell_h = mask.shape[1] / cols, mask.shape[0] / rows
    owner = {}
    boxes = {k: None for k in range(count)}
    for x0, y0, x1, y1, n, cx, cy, lab in comps:
        if n < min_px:
            continue
        k = min(rows - 1, int(cy // cell_h)) * cols + min(cols - 1, int(cx // cell_w))
        if k >= count:                                           # npr. prazna četvrtina kod 3 dizajna
            continue
        owner[lab] = k
        b = boxes[k]
        boxes[k] = (x0, y0, x1, y1) if b is None else (min(b[0], x0), min(b[1], y0), max(b[2], x1), max(b[3], y1))
    bg = tuple(int(v) for v in np.median(np.concatenate([np.asarray(rgb)[0], np.asarray(rgb)[-1]]), axis=0))
    out = []
    for k in range(count):
        b = boxes[k]
        if b is None:
            out.append((None, "dizajn nije nacrtan na svom mestu"))
            continue
        clash = [j for j, o in boxes.items() if j != k and o is not None
                 and min(b[2], o[2]) - max(b[0], o[0]) > 2 and min(b[3], o[3]) - max(b[1], o[1]) > 2]
        if clash:
            out.append((None, "dizajn se preklapa sa susednim"))
            continue
        pad = 4
        x0, y0 = max(0, (b[0] - pad) * scale), max(0, (b[1] - pad) * scale)
        x1, y1 = min(W, (b[2] + pad) * scale), min(H, (b[3] + pad) * scale)
        crop = rgb.crop((x0, y0, x1, y1))
        # tuđi delovi u isečku -> boja pozadine
        ys = np.clip(np.arange(y0, y1) // scale, 0, labels.shape[0] - 1)
        xs = np.clip(np.arange(x0, x1) // scale, 0, labels.shape[1] - 1)
        sub = labels[np.ix_(ys, xs)]
        others = [lab for lab, o in owner.items() if o != k]
        foreign = np.isin(sub, others) if others else np.zeros(sub.shape, dtype=bool)
        if foreign.any():
            arr = np.asarray(crop).copy()
            arr[foreign] = bg
            crop = Image.fromarray(arr)
        framed = Image.new("RGB", (crop.width + 48, crop.height + 48), bg)   # okvir u boji pozadine za skidanje po boji
        framed.paste(crop, (24, 24))
        out.append((framed, ""))
    return out


def fal_upload(data, content_type="image/png"):
    """Fajl za Fal model: CDN preko fal_client (preporuka Fal-a); bez njega data URI."""
    try:
        import fal_client
        return fal_client.upload(data, content_type)
    except Exception as e:
        if "No module" not in str(e):
            print(f"    (fal upload: {redact(e)[:100]}; šaljem kao data URI)")
        import base64
        return f"data:{content_type};base64," + base64.b64encode(data).decode()


def upscale_image(img):
    """AI uvećanje 4x na Fal-u (dizajn je još na jednobojnoj pozadini). Greška = vraća None, pa ide obično uvećanje."""
    if UPSCALER in ("none", "off", "0", ""):
        return None
    buf = BytesIO()
    img.save(buf, "PNG")
    try:
        url = fal_upload(buf.getvalue())
        if UPSCALER == "seedvr":
            r = http_request("POST", "https://fal.run/fal-ai/seedvr/upscale/image", headers=fal_headers(), timeout=300,
                             retries=2, json={"image_url": url, "upscale_mode": "factor", "upscale_factor": 4,
                                              "output_format": "png"})
        else:
            r = http_request("POST", "https://fal.run/fal-ai/recraft/upscale/crisp", headers=fal_headers(), timeout=300,
                             retries=2, json={"image_url": url})
        big = Image.open(BytesIO(http_request("GET", r.json()["image"]["url"]).content)).convert("RGB")
        if big.width < img.width * 1.5:
            raise RuntimeError(f"uvećana slika je premala ({big.size})")
        IMAGE_LOG["upscaled"] += 1
        return big
    except Exception as e:
        IMAGE_LOG["upscale_failed"] += 1
        print(f"    (AI uvećanje nije uspelo: {redact(e)[:150]}; uvećavam obično)")
        return None


def cut_out(rgb_img):
    """Skidanje jednobojne pozadine (senke u boji pozadine, džepovi unutar slova) + uklanjanje odsjaja + sitne mrlje."""
    rgb_img = drop_panel(rgb_img)
    alpha, _ = chroma_alpha(rgb_img)
    out = rgb_img.convert("RGBA")
    out.putalpha(alpha)
    band = max(4, round(max(rgb_img.size) / 500))
    out = despill(out, chroma_kind(rgb_img), band=band)
    return split_pieces(out, border_color(rgb_img))


def check_cutout(cut, design):
    if not VERIFY_IMAGE_TEXT:
        return True, ""
    preview = Image.new("RGB", cut.size, (175, 175, 175))
    preview.paste(cut, (0, 0), cut)
    preview.thumbnail((1400, 1400))
    buf = BytesIO()
    preview.save(buf, "PNG")
    return check_design_text(buf.getvalue(), design["text"], design["animal"])


def same_shape(a, b, size=256):
    """Da li dva izreza imaju isti oblik (najviše 3% razlike)? Provera teksta i ptice je rađena samo na manjem izrezu."""
    def shape(im):
        al = im.getchannel("A")
        box = al.point(lambda p: 255 if p > 100 else 0).getbbox()
        return None if not box else np.asarray(al.crop(box).resize((size, size), Image.Resampling.BOX)) > 127
    x, y = shape(a), shape(b)
    if x is None or y is None:
        return False
    return float((x != y).mean()) <= 0.03


def finish_design(crop, design, out_path):
    """Isečak sa slike -> provera -> AI uvećanje -> skidanje pozadine -> platno TARGET_SIZE. Vraća (ok, napomena)."""
    cut, _ = cut_out(crop)
    ok, note = check_cutout(cut, design)
    if not ok and not KEEP_FLAGGED:
        return False, note
    big = upscale_image(crop)                       # tek posle provere: loš dizajn se ne plaća
    if big is not None:
        try:
            big_cut, _ = cut_out(big)
            if same_shape(cut, big_cut):
                cut = big_cut
            else:
                print("    (uvećana slika je isečena drugačije od proverene; koristim proverenu)")
        except RuntimeError as e:
            print(f"    (uvećana slika nije isečena: {redact(e)[:100]}; koristim proverenu)")
    if STICKER_BORDER:
        cut = add_sticker_border(cut)
    canvas = to_canvas(cut, TARGET_SIZE, edge_rgb=(255, 255, 255) if STICKER_BORDER else (0, 0, 0))
    canvas.save(out_path, "PNG", compress_level=6)
    del canvas, cut, big
    return True, note


def image_summary():
    """Red za Telegram: odakle su slike i koliko su otprilike koštale."""
    parts = []
    if IMAGE_LOG["magnific"]:
        parts.append(f"{IMAGE_LOG['magnific']} slika preko Magnific-a ({MAGNIFIC_MODEL})")
    if IMAGE_LOG["fal"]:
        parts.append(f"{IMAGE_LOG['fal']} slika preko Fal-a (Muse Image 2, ~${IMAGE_LOG['fal'] * 0.01:.2f})")
    line = "🖼 " + ", ".join(parts) if parts else "🖼 nijedna slika"
    if IMAGE_LOG["upscaled"]:
        per = 0.013 if UPSCALER == "seedvr" else 0.004
        line += f"; AI uvećanje ({UPSCALER}) {IMAGE_LOG['upscaled']}x ~${IMAGE_LOG['upscaled'] * per:.2f}"
    if IMAGE_LOG["upscale_failed"]:
        line += f"; {IMAGE_LOG['upscale_failed']}x obično uvećanje (AI nije uspelo)"
    if IMAGE_LOG["magnific_off"] and USE_MAGNIFIC and MAGNIFIC_API_KEY:
        line += f"\n⚠ Magnific nije prihvatio {MAGNIFIC_MODEL}: {IMAGE_LOG['magnific_off'][:160]}"
    return line + "\n"


def make_bird_designs(designs, folder_path, taken):
    """Svi dizajni jedne ptice na jednoj slici. Drugi pokušaj (SHEET_ATTEMPTS) pravi novu sliku SAMO sa dizajnima koji
    nisu prošli proveru. Vraća listu gotovih stavki (kao stari tok) i listu napomena za Telegram."""
    bird = designs[0]["animal"]
    pending = list(designs)
    made, notes, paid = [], [], False
    for attempt in range(1, SHEET_ATTEMPTS + 1):
        if not pending:
            break
        prompt, (cols, rows, w, h) = build_sheet_prompt(pending, bird)
        t0 = time.time()
        try:
            content, provider = generate_sheet(prompt, w, h)
            sheet = Image.open(BytesIO(content)).convert("RGB")
        except Exception as e:
            print(f"  ✗ Slika sa {len(pending)} dizajna nije napravljena (pokušaj {attempt}): {redact(e)[:200]}")
            continue
        paid = True
        print(f"  🖼 Slika {sheet.width}x{sheet.height} sa {len(pending)} dizajna ({provider}, {time.time() - t0:.0f} s)")
        parts = split_sheet(sheet, cols, rows, len(pending))
        failed = []
        for d, (crop, note) in zip(pending, parts):
            label = f"[{CONCEPT_TYPES[d['type']][0]}] {d['title']}"
            if crop is None:
                print(f"    ✗ {label}: {note}")
                failed.append((d, note))
                continue
            file_name = unique_name(folder_path, safe_name(d["title"].split(" - ")[0]), ".png", taken)
            path = os.path.join(folder_path, file_name)
            try:
                ok, note = finish_design(crop, d, path)
            except Exception as e:
                ok, note = False, f"obrada nije uspela: {redact(e)[:150]}"
            if not ok:
                taken.discard(file_name.lower())          # ime se oslobađa za novi pokušaj (bez " 2" u imenu)
                if os.path.exists(path):
                    os.remove(path)
                print(f"    ✗ {label}: {note}")
                failed.append((d, note))
                continue
            print(f"    ✓ {label}  ({crop.width}x{crop.height} px isečak)" + (f"  ⚠ {note}" if note else ""))
            made.append(dict(d, folder=os.path.basename(folder_path), file_name=file_name, file_path=path,
                             needs_review=bool(note), review_note=note))
        pending = [d for d, _ in failed]
        if pending and attempt < SHEET_ATTEMPTS:
            print(f"  ⟳ {len(pending)} dizajn(a) nije prošlo proveru -> nova slika samo sa njima")
        elif pending:
            notes += [f"'{d['text'] or d['title']}' odbačen ({n})" for d, n in failed]
    index = {d["title"]: i for i, d in enumerate(designs)}
    made.sort(key=lambda m: index.get(m["title"], 99))
    return made, notes, paid


# ---------------------------------------------------------------------------
# 5) IZLAZ: LISTING FAJLOVI
# ---------------------------------------------------------------------------
def format_design_block(index, it):
    """Isti oblik kao u starom botu, da se naslov / opis / tagovi lako kopiraju u Redbubble."""
    lines = [f"--- DIZAJN {index} ---"]
    if it.get("needs_review"):
        lines.append(f"!!! PROVERI SLIKU PRE UPLOADA: {it.get('review_note', '')}".rstrip())
    lines += [
        f"Naslov: {it['title']}",
        f"Opis: {it['description']}",
        f"Tagovi: {', '.join(it['tags'])}",
        f"Slika (Ime fajla): {it['file_name']}",
        f"Tip: {CONCEPT_TYPES[it['type']][0]} | Stil: {it['style']} | Tekst na dizajnu: {it['text'] or '(bez teksta)'}",
        f"Koncept: {it['concept']}",
        "",
    ]
    return "\n".join(lines) + "\n"


def write_listings(results, today):
    """Za svaku životinju: <životinja>_podaci.txt u NJENOM folderu + jedan zajednički podaci_<datum>.txt za Telegram.
    Bez CSV-a. Vraća ({folder: putanja}, putanja_zajedničkog_fajla)."""
    by_animal = {}
    for item in results:
        by_animal.setdefault(item["folder"], []).append(item)

    txt_paths, combined = {}, []
    for folder, items in by_animal.items():
        path = os.path.join(OUTPUT_DIR, folder, f"{folder}_podaci.txt")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        blocks = [format_design_block(index, it) for index, it in enumerate(items, 1)]
        with open(path, "w", encoding="utf-8") as f:
            f.write("".join(blocks))
        txt_paths[folder] = path
        combined.append(f"==================== {folder.upper()} ====================\n\n" + "".join(blocks))

    combined_path = f"podaci_{today.isoformat()}.txt"
    with open(combined_path, "w", encoding="utf-8") as f:
        f.write("\n".join(combined))
    return txt_paths, combined_path


# ---------------------------------------------------------------------------
# 6) TELEGRAM
# ---------------------------------------------------------------------------
def tg_url(method):
    return f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}"


def tg_send_message(text):
    try:
        requests.request("POST", tg_url("sendMessage"), data={"chat_id": TELEGRAM_CHAT_ID, "text": text[:4000]}, timeout=30)
    except Exception as e:
        print(f"Telegram poruka nije poslata: {redact(e)[:150]}")


def tg_send_document(path, caption, retries=3):
    for attempt in range(1, retries + 1):
        try:
            with open(path, "rb") as f:
                r = requests.request("POST", tg_url("sendDocument"), data={"chat_id": TELEGRAM_CHAT_ID, "caption": caption[:1000]},
                                     files={"document": f}, timeout=180)
            if r.status_code == 200:
                return True
            print(f"❌ Telegram {r.status_code}: {redact(r.text)[:200]}")
        except requests.exceptions.RequestException as e:
            print(f"⏳ Pokušaj {attempt} nije uspeo: {redact(e)[:150]}")
        time.sleep(5 * attempt)
    return False


def build_chunks(files_by_folder, max_bytes):
    """Pakuje po životinjama: u jedan ZIP idu cele životinje (ceo folder) dok staje u limit;
    tek ako jedna životinja sama prelazi limit, deli se na više ZIP-ova."""
    chunks, current, size = [], {}, 0
    for folder, files in files_by_folder.items():
        total = sum(os.path.getsize(local) for local, _ in files)
        if current and size + total > max_bytes:
            chunks.append(current)
            current, size = {}, 0
        for local, arc in files:
            fsize = os.path.getsize(local)
            if fsize > max_bytes:
                print(f"⚠ {arc} ima {fsize / 1024 / 1024:.0f} MB i ne može preko Telegrama (limit 50 MB); ostaje u {OUTPUT_DIR}/.")
                continue
            if current and size + fsize > max_bytes:
                chunks.append(current)
                current, size = {}, 0
            current[local] = arc
            size += fsize
    if current:
        chunks.append(current)
    return chunks


def send_telegram(files_by_folder, txt_paths, summary, combined_txt, today):
    """files_by_folder: {folder: [(putanja_slike, ime_u_zip-u), ...]}; txt_paths: {folder: putanja do *_podaci.txt};
    combined_txt: zajednički txt sa svim naslovima, opisima i tagovima (šalje se kao poseban fajl, pre ZIP-ova)."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("Telegram podaci nedostaju u GitHub Secrets.")
        return
    chunks = build_chunks(files_by_folder, 48 * 1024 * 1024)

    tg_send_message(summary)
    ok_txt = tg_send_document(combined_txt, "📋 Naslovi, opisi i tagovi za sve dizajne (txt)")
    print(f"{'✅' if ok_txt else '🚨'} Telegram txt {'poslan' if ok_txt else 'NIJE poslan'}")
    today = today.isoformat()
    for i, chunk in enumerate(chunks, 1):
        zip_name = f"redbubble_{today}_deo_{i}.zip"
        with zipfile.ZipFile(zip_name, "w", zipfile.ZIP_DEFLATED) as z:
            for local, arc in chunk.items():
                z.write(local, arcname=arc)
            # svaki folder u ZIP-u dobija svoj *_podaci.txt (naslov, opis, tagovi), čak i kad je životinja podeljena na više ZIP-ova
            for folder in sorted({arc.split("/")[0] for arc in chunk.values()}):
                if folder in txt_paths:
                    z.write(txt_paths[folder], arcname=f"{folder}/{os.path.basename(txt_paths[folder])}")
        ok = tg_send_document(zip_name, f"🚀 Redbubble dizajni, deo {i}/{len(chunks)} ({TARGET_SIZE}x{TARGET_SIZE} px)")
        print(f"{'✅' if ok else '🚨'} Telegram paket {i}/{len(chunks)} {'poslan' if ok else 'NIJE poslan'}")


# ---------------------------------------------------------------------------
# GLAVNI TOK
# ---------------------------------------------------------------------------
def main():
    today = datetime.date.today()
    if not GEMINI_API_KEY:
        sys.exit("Nedostaje GEMINI_API_KEY u GitHub Secrets!")
    if not FAL_KEY and not METADATA_ONLY:
        sys.exit("Nedostaje FAL_KEY u GitHub Secrets!")

    used = load_used_animals()
    history = load_history()
    history.setdefault("designs", [])
    n_character = DESIGNS_PER_ANIMAL - IDIOMS_PER_ANIMAL - BIRDER_PER_ANIMAL
    print(f"🤖 [FAZA 1] Biram {ANIMALS_PER_RUN} ptica (Britanija + Severna Amerika + omiljene, sezona, stvarna potražnja)...")
    animals = pick_animals(used, history, today, ANIMALS_PER_RUN + 3)     # +3 rezerve: ako neka ptica padne, uskače sledeća
    if not animals:
        sys.exit(f"Nema ptica za danas: sve su rađene u poslednjih {REPEAT_AFTER_DAYS} dana. Dodaj nove ptice u BIRDS.")
    print(f"🎯 Lista za danas: {', '.join(a.upper() for a in animals[:ANIMALS_PER_RUN])}  "
          f"(rezerve: {', '.join(animals[ANIMALS_PER_RUN:]) or 'nema'})  "
          f"(po ptici: {IDIOMS_PER_ANIMAL} idiom + {BIRDER_PER_ANIMAL} birder + {n_character} karakter)")
    print("🔎 Istražujem stvarne pretrage za teme (birding, night owl, introvert...)...")
    theme_kw = research_theme_keywords()

    results, done, failures = [], 0, []
    for animal in animals:
        if done >= ANIMALS_PER_RUN:
            break
        print(f"\n--- Ptica {done + 1}/{ANIMALS_PER_RUN}: {animal.upper()} ---")
        t_bird = time.time()
        try:
            animal_kw = {animal: research_keywords(animal)}
            slots = ([{"type": "idiom", "animal": animal} for _ in range(IDIOMS_PER_ANIMAL)]
                     + [{"type": "birder", "animal": animal} for _ in range(BIRDER_PER_ANIMAL)]
                     + [{"type": "character", "animal": animal} for _ in range(n_character)])
            for i, s_ in enumerate(slots, 1):
                s_["id"] = f"s{i}"
            designs = generate_concepts(slots, theme_kw, animal_kw, today, history)
            if len(designs) < len(slots):
                failures.append(f"{animal}: Gemini dao {len(designs)}/{len(slots)} ispravnih koncepata")
            if len(designs) < MIN_DESIGNS_PER_ANIMAL:
                raise RuntimeError(f"samo {len(designs)} validnih koncepata (minimum {MIN_DESIGNS_PER_ANIMAL})")

            folder = safe_name(animal)
            folder_path = os.path.join(OUTPUT_DIR, folder)
            os.makedirs(folder_path, exist_ok=True)
            made, taken = [], set()
            for j, d in enumerate(designs, 1):
                print(f"  -> Dizajn {j}/{len(designs)} [{CONCEPT_TYPES[d['type']][0]}] {d['title']}  |  "
                      f"tekst: {d['text'] or '(bez teksta)'}  |  {d['style']}")
            if METADATA_ONLY:
                made = [dict(d, folder=folder, file_name="(slika nije generisana: METADATA_ONLY)", file_path="",
                             needs_review=False, review_note="") for d in designs]
            elif _MUSE:
                made, notes, paid = make_bird_designs(designs, folder_path, taken)
                failures += [f"{animal}: {n}" for n in notes]
                if not made and paid:
                    # slika je plaćena, a nijedan dizajn nije prošao: ptica se ne menja rezervnom (bez novog troška)
                    print(f"  ⚠ {animal}: nijedan dizajn sa slike nije prošao proveru; ne pravim novu sliku")
                    failures.append(f"{animal}: nijedan dizajn nije prošao proveru (nova slika se ne pravi)")
                    done += 1
                    continue
            else:
                for d in designs:
                    file_name = unique_name(folder_path, safe_name(d["title"].split(" - ")[0]), ".png", taken)
                    item = dict(d, folder=folder, file_name=file_name, file_path=os.path.join(folder_path, file_name),
                                needs_review=False, review_note="")
                    try:
                        item.update(make_design_image(d, item["file_path"]))
                    except Exception as e:
                        print(f"  ✗ Dizajn preskočen: {redact(e)[:150]}")
                        continue
                    time.sleep(2)
                    made.append(item)

            if not made or (len(made) < MIN_DESIGNS_PER_ANIMAL and not _MUSE):   # Muse: šalje se i jedan jedini dizajn
                raise RuntimeError(f"uspelo samo {len(made)} slika")
            results.extend(made)
            done += 1
            print(f"  ⏱ {animal}: {len(made)} dizajna za {(time.time() - t_bird) / 60:.1f} min")
            if len(made) < len(designs) and not _MUSE:
                failures.append(f"{animal}: {len(designs) - len(made)} slika nije uspelo (Fal greška)")
            if not METADATA_ONLY:        # METADATA_ONLY je suvi test: životinje se ne troše
                used.append(animal)
                save_used_animals(used)
                for m in made:
                    history["designs"].append({"date": today.isoformat(), "type": m["type"], "animal": animal,
                                               "title": m["title"], "text": m["text"], "primary_keyword": m["primary_keyword"]})
                save_history(history)
        except Exception as e:
            print(f"❌ Greška na ptici {animal}: {redact(e)[:200]} -> uskače rezervna ptica")
            failures.append(f"{animal} preskočena: {redact(e)[:120]}")
            if not METADATA_ONLY:
                history["failed"][animal] = history["failed"].get(animal, 0) + 1
                save_history(history)
        time.sleep(3)

    if not results:
        sys.exit("Nijedan dizajn nije napravljen. Pogledaj greške iznad.")

    txt_paths, combined_txt = write_listings(results, today)
    review = [r for r in results if r.get("needs_review")]
    counts = {t: sum(r["type"] == t for r in results) for t in CONCEPT_TYPES}
    summary = (f"✅ Feathered Gossip bot {today.isoformat()}: {len(results)} dizajna "
               f"({counts['idiom']} idiom, {counts['birder']} birder, {counts['character']} karakter), "
               f"{len(txt_paths)} ptica ({', '.join(txt_paths)}).\n"
               + (f"⚠ {len(review)} slika za ručnu proveru (u *_podaci.txt piše !!! PROVERI SLIKU).\n" if review else "")
               + (image_summary() if _MUSE and not METADATA_ONLY else "")
               + ("ℹ " + "; ".join(failures) + "\n" if failures else "")
               + "U folderu svake ptice je <ptica>_podaci.txt sa naslovom, opisom i tagovima za svaki dizajn.")
    print("\n" + summary)

    if METADATA_ONLY:
        for it in results:
            print(f"\n[{CONCEPT_TYPES[it['type']][0]}] {it['title']}\n  tekst: {it['text'] or '(bez teksta)'} | {it['style']}"
                  f"\n  koncept: {it['concept']}\n  tagovi: {', '.join(it['tags'])}\n  opis: {it['description']}")
        return

    files_by_folder = {}
    for it in results:
        files_by_folder.setdefault(it["folder"], []).append((it["file_path"], f"{it['folder']}/{it['file_name']}"))
    send_telegram(files_by_folder, txt_paths, summary, combined_txt, today)


if __name__ == "__main__":
    main()
