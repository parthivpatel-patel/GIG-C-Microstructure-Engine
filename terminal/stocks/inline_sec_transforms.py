"""SEC Inline XBRL (ixt-sec 2015-08-31) and extended Registry 4/5 transformations.

Bounded, deterministic, fail-closed implementations of published SEC EDGAR
Inline XBRL transformations (`http://www.sec.gov/inlineXBRL/transformation/2015-08-31`)
and additional XBRL International Transformation Registry 4/5 month-name date
tables (`fr`, `de`, `es`).
"""
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_DOWN
import re
from .xbrl_instance import XBRLError

SEC_TRANSFORMS = 'http://www.sec.gov/inlineXBRL/transformation/2015-08-31'

_COLLAPSE = re.compile(r'[ \t\r\n]+')
_DEC_RE = re.compile(r'([+-]?)(?:([0-9]+)(?:\.([0-9]+))?|\.([0-9]+))')

# Ballot box characters (Unicode Miscellaneous Symbols U+2610..U+2612).
_BALLOT_FALSE = frozenset(('\u2610',))
_BALLOT_TRUE = frozenset(('\u2611', '\u2612'))

# English cardinal/ordinal word tables for numwordsen and durwordsen.
_SMALL_WORDS = {
    'zero': 0, 'no': 0, 'none': 0,
    'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5,
    'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10,
    'eleven': 11, 'twelve': 12, 'thirteen': 13, 'fourteen': 14, 'fifteen': 15,
    'sixteen': 16, 'seventeen': 17, 'eighteen': 18, 'nineteen': 19,
}
_TENS_WORDS = {
    'twenty': 20, 'thirty': 30, 'forty': 40, 'fifty': 50,
    'sixty': 60, 'seventy': 70, 'eighty': 80, 'ninety': 90,
}
_SCALE_WORDS = {
    'thousand': 10**3,
    'million': 10**6,
    'billion': 10**9,
    'trillion': 10**12,
}

_QUARTER_ORDINALS = {
    '1': 1, '1st': 1, 'first': 1, 'q1': 1,
    '2': 2, '2nd': 2, 'second': 2, 'q2': 2,
    '3': 3, '3rd': 3, 'third': 3, 'q3': 3,
    '4': 4, '4th': 4, 'fourth': 4, 'q4': 4,
}
_QUARTER_ENDS = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}

_DURATION_UNITS = {
    'year': 'Y', 'years': 'Y', 'yr': 'Y', 'yrs': 'Y',
    'month': 'M', 'months': 'M', 'mo': 'M', 'mos': 'M',
    'week': 'W', 'weeks': 'W', 'wk': 'W', 'wks': 'W',
    'day': 'D', 'days': 'D',
    'hour': 'H', 'hours': 'H', 'hr': 'H', 'hrs': 'H',
    'minute': 'MIN', 'minutes': 'MIN', 'min': 'MIN', 'mins': 'MIN',
    'second': 'S', 'seconds': 'S', 'sec': 'S', 'secs': 'S',
}

# SEC Entity Filer Category canonical values (DEI taxonomy / EDGAR XBRL Guide).
_FILER_CATEGORIES = {
    'large accelerated filer': 'Large Accelerated Filer',
    'accelerated filer': 'Accelerated Filer',
    'non-accelerated filer': 'Non-accelerated Filer',
    'non accelerated filer': 'Non-accelerated Filer',
}

# SEC EDGAR Exchange Name -> Official EDGAR Exchange Code.
_EXCHANGE_NAMES = {
    'new york stock exchange': 'NYSE',
    'the new york stock exchange': 'NYSE',
    'nyse': 'NYSE',
    'nyse american': 'NYSEAMER',
    'nyse american llc': 'NYSEAMER',
    'nyse mkt': 'NYSEAMER',
    'nyse arca': 'NYSEARCA',
    'nyse arca inc': 'NYSEARCA',
    'nyse national': 'NYSENAT',
    'nyse chicago': 'CHX',
    'chicago stock exchange': 'CHX',
    'nasdaq': 'NASDAQ',
    'the nasdaq stock market': 'NASDAQ',
    'the nasdaq stock market llc': 'NASDAQ',
    'nasdaq stock market': 'NASDAQ',
    'nasdaq global select market': 'NASDAQ',
    'nasdaq global market': 'NASDAQ',
    'nasdaq capital market': 'NASDAQ',
    'nasdaq bx': 'BX',
    'nasdaq phlx': 'Phlx',
    'cboe bzx': 'CboeBZX',
    'cboe bzx exchange': 'CboeBZX',
    'cboe byx': 'CboeBYX',
    'cboe byx exchange': 'CboeBYX',
    'cboe edga': 'CboeEDGA',
    'cboe edga exchange': 'CboeEDGA',
    'cboe edgx': 'CboeEDGX',
    'cboe edgx exchange': 'CboeEDGX',
    'investors exchange': 'IEX',
    'investors exchange llc': 'IEX',
    'iex': 'IEX',
    'long-term stock exchange': 'LTSE',
    'ltse': 'LTSE',
    'memx': 'MEMX',
    'memx llc': 'MEMX',
    'miax pearl': 'PEARL',
    'box': 'BOX',
    'otc': 'OTC',
}

# US States, DC, Territories, and Canadian Provinces/Territories -> 2-letter code.
_STATE_PROV_NAMES = {
    'alabama': 'AL', 'alaska': 'AK', 'arizona': 'AZ', 'arkansas': 'AR',
    'california': 'CA', 'colorado': 'CO', 'connecticut': 'CT', 'delaware': 'DE',
    'district of columbia': 'DC', 'florida': 'FL', 'georgia': 'GA', 'hawaii': 'HI',
    'idaho': 'ID', 'illinois': 'IL', 'indiana': 'IN', 'iowa': 'IA',
    'kansas': 'KS', 'kentucky': 'KY', 'louisiana': 'LA', 'maine': 'ME',
    'maryland': 'MD', 'massachusetts': 'MA', 'michigan': 'MI', 'minnesota': 'MN',
    'mississippi': 'MS', 'missouri': 'MO', 'montana': 'MT', 'nebraska': 'NE',
    'nevada': 'NV', 'new hampshire': 'NH', 'new jersey': 'NJ', 'new mexico': 'NM',
    'new york': 'NY', 'north carolina': 'NC', 'north dakota': 'ND', 'ohio': 'OH',
    'oklahoma': 'OK', 'oregon': 'OR', 'pennsylvania': 'PA', 'rhode island': 'RI',
    'south carolina': 'SC', 'south dakota': 'SD', 'tennessee': 'TN', 'texas': 'TX',
    'utah': 'UT', 'vermont': 'VT', 'virginia': 'VA', 'washington': 'WA',
    'west virginia': 'WV', 'wisconsin': 'WI', 'wyoming': 'WY',
    'puerto rico': 'PR', 'guam': 'GU', 'american samoa': 'AS',
    'northern mariana islands': 'MP', 'u s virgin islands': 'VI', 'virgin islands': 'VI',
    # Canadian provinces & territories (EDGAR state/province codes)
    'alberta': 'AB', 'british columbia': 'BC', 'manitoba': 'MB',
    'new brunswick': 'NB', 'newfoundland and labrador': 'NL', 'newfoundland': 'NL',
    'northwest territories': 'NT', 'nova scotia': 'NS', 'nunavut': 'NU',
    'ontario': 'ON', 'prince edward island': 'PE', 'quebec': 'QC',
    'saskatchewan': 'SK', 'yukon': 'YT', 'yukon territory': 'YT',
}

# Common ISO 3166-1 / EDGAR country names -> 2-letter ISO code.
_COUNTRY_NAMES = {
    'united states': 'US', 'united states of america': 'US', 'usa': 'US',
    'canada': 'CA', 'united kingdom': 'GB', 'great britain': 'GB',
    'ireland': 'IE', 'cayman islands': 'KY', 'bermuda': 'BM',
    'british virgin islands': 'VG', 'luxembourg': 'LU', 'netherlands': 'NL',
    'switzerland': 'CH', 'germany': 'DE', 'france': 'FR', 'spain': 'ES',
    'italy': 'IT', 'sweden': 'SE', 'norway': 'NO', 'denmark': 'DK',
    'finland': 'FI', 'belgium': 'BE', 'austria': 'AT', 'australia': 'AU',
    'new zealand': 'NZ', 'japan': 'JP', 'china': 'CN', 'hong kong': 'HK',
    'singapore': 'SG', 'south korea': 'KR', 'korea republic of': 'KR',
    'taiwan': 'TW', 'india': 'IN', 'israel': 'IL', 'brazil': 'BR',
    'mexico': 'MX', 'argentina': 'AR', 'chile': 'CL', 'colombia': 'CO',
    'south africa': 'ZA', 'jersey': 'JE', 'guernsey': 'GG', 'isle of man': 'IM',
    'marshall islands': 'MH', 'panama': 'PA', 'liberia': 'LR', 'bahamas': 'BS',
    'cyprus': 'CY', 'malta': 'MT', 'portugal': 'PT', 'poland': 'PL',
    'czech republic': 'CZ', 'czechia': 'CZ', 'greece': 'GR', 'turkey': 'TR',
    'united arab emirates': 'AE', 'saudi arabia': 'SA',
}

# EDGAR state/province/country table (Canadian provinces use A0..B0 in EDGAR, US states use 2-letter postal).
_EDGAR_CA_CODES = {
    'alberta': 'A0', 'british columbia': 'A1', 'manitoba': 'A2',
    'new brunswick': 'A3', 'newfoundland': 'A4', 'newfoundland and labrador': 'A4',
    'nova scotia': 'A5', 'ontario': 'A6', 'prince edward island': 'A7',
    'quebec': 'A8', 'saskatchewan': 'A9', 'yukon': 'B0', 'yukon territory': 'B0',
}

# Registry 4/5 non-English month-name tables (French, German, Spanish).
LOCALE_MONTHS = {
    'fr': {
        'janvier': 1, 'janv': 1, 'jan': 1,
        'fevrier': 2, 'février': 2, 'fevr': 2, 'févr': 2, 'fev': 2, 'fév': 2,
        'mars': 3, 'mar': 3,
        'avril': 4, 'avr': 4,
        'mai': 5,
        'juin': 6,
        'juillet': 7, 'juil': 7, 'juill': 7,
        'aout': 8, 'août': 8,
        'septembre': 9, 'sept': 9, 'sep': 9,
        'octobre': 10, 'oct': 10,
        'novembre': 11, 'nov': 11,
        'decembre': 12, 'décembre': 12, 'dec': 12, 'déc': 12,
    },
    'de': {
        'januar': 1, 'jan': 1, 'jänner': 1, 'jän': 1,
        'februar': 2, 'feb': 2, 'feber': 2,
        'märz': 3, 'maerz': 3, 'mrz': 3, 'mär': 3,
        'april': 4, 'apr': 4,
        'mai': 5,
        'juni': 6, 'jun': 6,
        'juli': 7, 'jul': 7,
        'august': 8, 'aug': 8,
        'september': 9, 'sept': 9, 'sep': 9,
        'oktober': 10, 'okt': 10,
        'november': 11, 'nov': 11,
        'dezember': 12, 'dez': 12,
    },
    'es': {
        'enero': 1, 'ene': 1,
        'febrero': 2, 'feb': 2,
        'marzo': 3, 'mar': 3,
        'abril': 4, 'abr': 4,
        'mayo': 5, 'may': 5,
        'junio': 6, 'jun': 6,
        'julio': 7, 'jul': 7,
        'agosto': 8, 'ago': 8,
        'septiembre': 9, 'setiembre': 9, 'sept': 9, 'sep': 9, 'set': 9,
        'octubre': 10, 'oct': 10,
        'noviembre': 11, 'nov': 11,
        'diciembre': 12, 'dic': 12,
    },
}


def _collapse(text):
    return _COLLAPSE.sub(' ', text).strip(' ')


def _norm_lookup_key(text):
    value = _collapse(text).lower()
    value = re.sub(r'[.,;:()]+', ' ', value)
    return _COLLAPSE.sub(' ', value).strip(' ')


def parse_numwords_en(text):
    """SEC ixt-sec:numwordsen — English words to exact non-negative integer string."""
    value = _collapse(text)
    if not value or len(value) > 256:
        raise XBRLError('inline_set_transform_lexical_subset')
    cleaned = re.sub(r'[-,]+', ' ', value.lower())
    tokens = [t for t in cleaned.split() if t != 'and']
    if not tokens:
        raise XBRLError('inline_set_transform_lexical_subset')
    if len(tokens) == 1 and tokens[0] in ('zero', 'no', 'none'):
        return '0'
    total = 0
    current = 0
    seen_number = False
    for token in tokens:
        if token in ('no', 'none', 'zero'):
            raise XBRLError('inline_set_transform_lexical_subset')
        if token in _SMALL_WORDS:
            current += _SMALL_WORDS[token]
            seen_number = True
        elif token in _TENS_WORDS:
            current += _TENS_WORDS[token]
            seen_number = True
        elif token == 'hundred':
            if current == 0:
                current = 100
            else:
                current *= 100
            seen_number = True
        elif token in _SCALE_WORDS:
            if current == 0:
                raise XBRLError('inline_set_transform_lexical_subset')
            total += current * _SCALE_WORDS[token]
            current = 0
            seen_number = True
        else:
            raise XBRLError('inline_set_transform_lexical_subset')
    if not seen_number:
        raise XBRLError('inline_set_transform_lexical_subset')
    return str(total + current)


def _parse_signed_decimal(text):
    value = _collapse(text)
    if not value or len(value) > 64 or not _DEC_RE.fullmatch(value):
        raise XBRLError('inline_set_transform_lexical_subset')
    try:
        num = Decimal(value)
    except InvalidOperation:
        raise XBRLError('inline_set_transform_lexical_subset') from None
    sign = '-' if num < 0 else ''
    return sign, abs(num)


def _format_duration(sign, years=0, months=0, days=0, hours=0, minutes=0, seconds=0):
    date_part = ''
    if years:
        date_part += f'{years}Y'
    if months:
        date_part += f'{months}M'
    if days:
        date_part += f'{days}D'
    time_part = ''
    if hours:
        time_part += f'{hours}H'
    if minutes:
        time_part += f'{minutes}M'
    if seconds:
        time_part += f'{seconds}S'
    if not date_part and not time_part:
        return 'P0D'
    return f'{sign}P{date_part}' + (f'T{time_part}' if time_part else '')


def _duryear(text):
    sign, val = _parse_signed_decimal(text)
    years = int(val.to_integral_value(rounding=ROUND_DOWN))
    rem_months = (val - years) * Decimal(12)
    months = int(rem_months.to_integral_value(rounding=ROUND_DOWN))
    rem_days = (rem_months - months) * Decimal('30.4375')
    days = int(rem_days.to_integral_value(rounding=ROUND_DOWN))
    return _format_duration(sign, years=years, months=months, days=days)


def _durmonth(text):
    sign, val = _parse_signed_decimal(text)
    months = int(val.to_integral_value(rounding=ROUND_DOWN))
    rem_days = (val - months) * Decimal('30.4375')
    days = int(rem_days.to_integral_value(rounding=ROUND_DOWN))
    return _format_duration(sign, months=months, days=days)


def _durweek(text):
    sign, val = _parse_signed_decimal(text)
    days = int((val * Decimal(7)).to_integral_value(rounding=ROUND_DOWN))
    return _format_duration(sign, days=days)


def _durday(text):
    sign, val = _parse_signed_decimal(text)
    days = int(val.to_integral_value(rounding=ROUND_DOWN))
    rem_hours = (val - days) * Decimal(24)
    hours = int(rem_hours.to_integral_value(rounding=ROUND_DOWN))
    rem_mins = (rem_hours - hours) * Decimal(60)
    minutes = int(rem_mins.to_integral_value(rounding=ROUND_DOWN))
    rem_secs = (rem_mins - minutes) * Decimal(60)
    seconds = int(rem_secs.to_integral_value(rounding=ROUND_DOWN))
    return _format_duration(sign, days=days, hours=hours, minutes=minutes, seconds=seconds)


def _durhour(text):
    sign, val = _parse_signed_decimal(text)
    hours = int(val.to_integral_value(rounding=ROUND_DOWN))
    rem_mins = (val - hours) * Decimal(60)
    minutes = int(rem_mins.to_integral_value(rounding=ROUND_DOWN))
    rem_secs = (rem_mins - minutes) * Decimal(60)
    seconds = int(rem_secs.to_integral_value(rounding=ROUND_DOWN))
    return _format_duration(sign, hours=hours, minutes=minutes, seconds=seconds)


def _durwordsen(text):
    value = _collapse(text)
    if not value or len(value) > 256:
        raise XBRLError('inline_set_transform_lexical_subset')
    cleaned = re.sub(r'[,;]+', ' ', value.lower())
    tokens = [t for t in cleaned.split() if t != 'and']
    if not tokens:
        raise XBRLError('inline_set_transform_lexical_subset')
    counts = {'Y': 0, 'M': 0, 'D': 0, 'H': 0, 'MIN': 0, 'S': 0}
    buf = []
    seen_unit = False
    for token in tokens:
        unit = _DURATION_UNITS.get(token)
        if unit is not None:
            if not buf:
                raise XBRLError('inline_set_transform_lexical_subset')
            if len(buf) == 1 and re.fullmatch(r'[0-9]+', buf[0]):
                qty = int(buf[0])
            else:
                qty = int(parse_numwords_en(' '.join(buf)))
            if unit == 'W':
                counts['D'] += qty * 7
            else:
                counts[unit] += qty
            buf = []
            seen_unit = True
        else:
            buf.append(token)
    if buf or not seen_unit:
        raise XBRLError('inline_set_transform_lexical_subset')
    return _format_duration(
        '', years=counts['Y'], months=counts['M'], days=counts['D'],
        hours=counts['H'], minutes=counts['MIN'], seconds=counts['S'],
    )


def _datequarterend(text):
    value = _collapse(text)
    if not value or len(value) > 64:
        raise XBRLError('inline_set_transform_lexical_subset')
    low = value.lower()
    # Patterns: "3rd quarter, 1999", "Q1 2024", "fourth quarter of 2023", "2024 Q2", "1999, 3rd quarter"
    m = re.fullmatch(
        r'(q[1-4]|(?:1st|2nd|3rd|4th|first|second|third|fourth|[1-4])(?:\s+quarter)?)'
        r'(?:\s*(?:,|of|\s)\s*)([0-9]{4})',
        low,
    )
    if m:
        q_tok, year_tok = m.group(1), m.group(2)
    else:
        m = re.fullmatch(
            r'([0-9]{4})(?:\s*(?:,|[-/ ])\s*)'
            r'(q[1-4]|(?:1st|2nd|3rd|4th|first|second|third|fourth|[1-4])(?:\s+quarter)?)',
            low,
        )
        if not m:
            raise XBRLError('inline_set_transform_lexical_subset')
        year_tok, q_tok = m.group(1), m.group(2)
    q_key = q_tok.replace('quarter', '').strip()
    quarter = _QUARTER_ORDINALS.get(q_key)
    if quarter is None:
        raise XBRLError('inline_set_transform_lexical_subset')
    month, day = _QUARTER_ENDS[quarter]
    try:
        return date(int(year_tok), month, day).isoformat()
    except ValueError:
        raise XBRLError('inline_set_transform_lexical_subset') from None


def transform_sec_nonnumeric(text, local):
    """Apply a published SEC ixt-sec non-numeric transformation."""
    value = _collapse(text)
    if local == 'boolballotbox':
        if value in _BALLOT_FALSE:
            return 'false'
        if value in _BALLOT_TRUE:
            return 'true'
        raise XBRLError('inline_set_transform_lexical_subset')
    if local == 'yesnoballotbox':
        if value in _BALLOT_FALSE:
            return 'No'
        if value in _BALLOT_TRUE:
            return 'Yes'
        raise XBRLError('inline_set_transform_lexical_subset')
    if local == 'duryear':
        return _duryear(text)
    if local == 'durmonth':
        return _durmonth(text)
    if local == 'durweek':
        return _durweek(text)
    if local == 'durday':
        return _durday(text)
    if local == 'durhour':
        return _durhour(text)
    if local == 'durwordsen':
        return _durwordsen(text)
    if local == 'datequarterend':
        return _datequarterend(text)
    if local == 'entityfilercategoryen':
        result = _FILER_CATEGORIES.get(_norm_lookup_key(text))
        if result is None:
            raise XBRLError('inline_set_transform_lexical_subset')
        return result
    if local == 'exchnameen':
        result = _EXCHANGE_NAMES.get(_norm_lookup_key(text))
        if result is None:
            raise XBRLError('inline_set_transform_lexical_subset')
        return result
    if local == 'stateprovnameen':
        result = _STATE_PROV_NAMES.get(_norm_lookup_key(text))
        if result is None:
            raise XBRLError('inline_set_transform_lexical_subset')
        return result
    if local == 'countrynameen':
        result = _COUNTRY_NAMES.get(_norm_lookup_key(text))
        if result is None:
            raise XBRLError('inline_set_transform_lexical_subset')
        return result
    if local == 'edgarprovcountryen':
        key = _norm_lookup_key(text)
        result = _EDGAR_CA_CODES.get(key) or _STATE_PROV_NAMES.get(key) or _COUNTRY_NAMES.get(key)
        if result is None:
            raise XBRLError('inline_set_transform_lexical_subset')
        return result
    raise XBRLError('inline_set_transform_unsupported')


def transform_sec_numeric(text, local):
    """Apply a published SEC ixt-sec numeric transformation."""
    if local == 'numwordsen':
        return parse_numwords_en(text)
    raise XBRLError('inline_set_transform_unsupported')


def transform_locale_date(value, local, short_year):
    """Apply Registry 4/5 fr/de/es month-name date transformations."""
    suffix = local[-3:]
    if suffix not in ('-fr', '-de', '-es'):
        return None
    lang = suffix[1:]
    months = LOCALE_MONTHS[lang]
    base = local[:-3]
    sep = r'[ ./,\-\u00a0]+'
    year_pat = r'([0-9]{4}|[0-9]{1,2})' if short_year else r'([0-9]{4})'
    day_pat = r'([0-9]{1,2})(?:er|e|º|\.)?' if lang in ('fr', 'es') else r'([0-9]{1,2})\.?'
    month_pat = r'([A-Za-zÀ-ÿ]+)\.?'
    if base == 'date-day-monthname-year':
        m = re.fullmatch(sep.join((day_pat, month_pat, year_pat)), value)
        if not m:
            raise XBRLError('inline_set_transform_lexical_subset')
        d, m_tok, y = int(m.group(1)), m.group(2).lower(), m.group(3)
        month = months.get(m_tok)
        if month is None:
            raise XBRLError('inline_set_transform_lexical_subset')
        year_int = int(y) + (2000 if len(y) < 4 else 0)
        try:
            return date(year_int, month, d).isoformat()
        except ValueError:
            raise XBRLError('inline_set_transform_lexical_subset') from None
    if base == 'date-day-monthname':
        m = re.fullmatch(sep.join((day_pat, month_pat)), value)
        if not m:
            raise XBRLError('inline_set_transform_lexical_subset')
        d, m_tok = int(m.group(1)), m.group(2).lower()
        month = months.get(m_tok)
        if month is None:
            raise XBRLError('inline_set_transform_lexical_subset')
        try:
            return '--' + date(2000, month, d).isoformat()[5:]
        except ValueError:
            raise XBRLError('inline_set_transform_lexical_subset') from None
    if base == 'date-monthname-year':
        m = re.fullmatch(sep.join((month_pat, year_pat)), value)
        if not m:
            raise XBRLError('inline_set_transform_lexical_subset')
        m_tok, y = m.group(1).lower(), m.group(2)
        month = months.get(m_tok)
        if month is None:
            raise XBRLError('inline_set_transform_lexical_subset')
        year_int = int(y) + (2000 if len(y) < 4 else 0)
        try:
            return date(year_int, month, 1).isoformat()[:7]
        except ValueError:
            raise XBRLError('inline_set_transform_lexical_subset') from None
    if base == 'date-year-monthname':
        m = re.fullmatch(sep.join((year_pat, month_pat)), value)
        if not m:
            raise XBRLError('inline_set_transform_lexical_subset')
        y, m_tok = m.group(1), m.group(2).lower()
        month = months.get(m_tok)
        if month is None:
            raise XBRLError('inline_set_transform_lexical_subset')
        year_int = int(y) + (2000 if len(y) < 4 else 0)
        try:
            return date(year_int, month, 1).isoformat()[:7]
        except ValueError:
            raise XBRLError('inline_set_transform_lexical_subset') from None
    return None
