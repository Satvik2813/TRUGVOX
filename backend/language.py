"""Offline language-variety estimate for RT-05 feedback (all Latin script).

RT-05 texts are English, Hinglish, transliterated Tamil or transliterated Marathi. There is no
language column, so this uses common function words of each variety. It is a transparent
heuristic estimate for analytics, not a trained classifier, and is labelled as such everywhere.
"""
import re

WORD = re.compile(r"[a-z]+")
MARKERS = {
    'Hinglish': {'hai', 'hain', 'nahi', 'nahin', 'kya', 'bahut', 'bhi', 'tha', 'thi', 'hua', 'hui', 'gaya', 'gayi', 'kar', 'karo',
                 'kiya', 'mein', 'mujhe', 'humko', 'koi', 'kuch', 'aur', 'wala', 'wali', 'yaar', 'bhai', 'raha', 'rahi', 'diya',
                 'liya', 'abhi', 'kab', 'kyun', 'sab', 'bilkul', 'accha', 'acha', 'ekdum', 'paisa', 'nai', 'hoga', 'karna',
                 'ke', 'se', 'ki', 'ka', 'ko', 'ho', 'yeh', 'woh', 'jo', 'diye', 'aapka', 'hamara', 'ummeed', 'theek', 'jaldi',
                 'kaise', 'karein', 'kabhi', 'pe', 'hamesha', 'aapki', 'dijiye', 'dhyaan', 'sirf', 'hoti', 'jata', 'kaun', 'kahan', 'kitna', 'lekin', 'matlab', 'chahiye', 'pata', 'baar', 'galti'},
    'Tamil': {'illa', 'ille', 'romba', 'enna', 'vandhu', 'vanthu', 'irukku', 'iruku', 'irundhu', 'pannunga', 'sollunga',
              'aachu', 'achu', 'thaan', 'kudukka', 'kudunga', 'vaanga', 'panna', 'pannala', 'ellam', 'innum', 'konjam',
              'theriyala', 'sonnaanga', 'pochu', 'podala', 'naan', 'neenga', 'unga', 'enga', 'inga', 'anga', 'yaarum',
              'vendam', 'venum', 'paathu', 'paarunga', 'mudiyala', 'kidaikkala', 'sari', 'ippo', 'ennoda',
              'da', 'ku', 'ma', 'ellaa', 'sariya', 'panninom', 'pannom', 'pannitom', 'irukkanga', 'varala', 'ponga',
              'apdi', 'appadi', 'odane', 'eppo', 'yen', 'vandhanga', 'kaasu', 'kadaila', 'paal', 'nalla', 'mosam',
              'indha', 'kadai', 'varudhu', 'dhaan', 'eppadi', 'mudiyum', 'nadandhadhu', 'vanakkam', 'romba', 'kuduthanga'},
    'Marathi': {'ahe', 'aahe', 'ahet', 'khup', 'kay', 'zala', 'zhala', 'jhala', 'zali', 'madhe', 'madhye',
                'pan', 'kadhi', 'tumhi', 'amhi', 'nako', 'mhanun', 'dila', 'ghetla', 'aala', 'gela', 'nahiye',
                'kahi', 'sagla', 'sagle', 'kiti', 'mala', 'amchya', 'tumchya', 'kara', 'kela', 'keli', 'hotya', 'ahot',
                'cha', 'chya', 'chi', 'var', 'ani', 'hote', 'aapla', 'dya', 'kadun', 'aata', 'lihilay', 'mhanala', 'ithe',
                'kasa', 'kashi', 'majhya', 'majha', 'tar', 'pudhe', 'zalay', 'navhta', 'mi',
                'nantar', 'kade', 'paiki', 'fakt', 'fkat', 'naste', 'lagli', 'lagla', 'neet', 'sangitla', 'chalu', 'ekach',
                'milel', 'mhnl', 'mhanle', 'kahich', 'nahin', 'bharla', 'thambava', 'laksha', 'ughadat', 'ughadatach'},
}
SHARED = {'nahi': ('Hinglish', 'Marathi')}  # resolved by the other markers present


def estimate(text):
    """Return (variety, confidence) where variety is English, Hinglish, Tamil or Marathi."""
    words = WORD.findall((text or '').lower())
    if not words:
        return 'Unknown', 0.0
    scores = {name: sum(w in markers for w in words) for name, markers in MARKERS.items()}
    if 'nahi' in words and scores['Marathi'] > scores['Hinglish']:
        scores['Hinglish'] -= words.count('nahi')
    best = max(scores, key=scores.get)
    hits = scores[best]
    if hits == 0:
        return 'English', round(min(0.9, 0.5 + 0.02 * len(words)), 2)
    margin = hits - max(v for k, v in scores.items() if k != best)
    if margin <= 0:
        return 'Mixed / uncertain', 0.3
    return best, round(min(0.95, 0.5 + 0.15 * margin + 0.05 * hits), 2)
