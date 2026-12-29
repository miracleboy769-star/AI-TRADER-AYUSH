import os
import re
from datetime import datetime, timezone
from flask import Flask, jsonify, request, send_from_directory
import requests

app = Flask(__name__, static_folder=None)
SESSION = requests.Session()
SESSION.headers.update({'User-Agent': 'AYUSH-AI-BOT/1.0 (+market-data client)', 'Accept': 'application/json'})
TD_BASE = 'https://api.twelvedata.com/time_series'
OTC_BASE = 'https://otcharts.com'
LIVE_INTERVALS = {'1m': '1min', '5m': '5min', '15m': '15min'}
OTC_TIMEFRAMES = {'5s': 5, '10s': 10, '15s': 15, '30s': 30, '45s': 45, '1m': 60, '2m': 120, '3m': 180, '5m': 300, '10m': 600, '15m': 900}
SYMBOL_RE = re.compile(r'^[A-Za-z0-9_./:#-]{2,40}$')


def error(message, status=400):
    return jsonify({'status': 'error', 'message': message}), status


def parse_stamp(raw, venue=None):
    if raw is None:
        return None
    try:
        if isinstance(raw, (int, float)) or str(raw).isdigit():
            value = float(raw)
            # OTCharts timestamps for Pocket Option OTC use the venue clock (UTC+2).
            if venue == 'otc':
                value -= 7200
            return value
        dt = datetime.fromisoformat(str(raw).replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except (ValueError, TypeError, OverflowError):
        return None


def normalize_candles(payload, venue=None, minimum=60):
    if not isinstance(payload, dict):
        raise ValueError('Feed response must be a JSON object.')
    if payload.get('status') == 'error' or payload.get('error') or payload.get('code'):
        raise ValueError(payload.get('message') or payload.get('error') or 'Market provider returned an error.')
    rows = payload.get('values') or payload.get('candles') or payload.get('data')
    if isinstance(rows, dict):
        rows = rows.get('values') or rows.get('candles') or rows.get('data')
    if not isinstance(rows, list):
        raise ValueError('Provider response has no values[] or candles[] array.')
    clean = []
    for row in rows:
        try:
            raw_time = row.get('datetime') or row.get('time') or row.get('timestamp')
            stamp = parse_stamp(raw_time, venue)
            candle = {
                'datetime': datetime.fromtimestamp(stamp, timezone.utc).isoformat() if stamp is not None else str(raw_time or ''),
                'open': float(row['open']), 'high': float(row['high']),
                'low': float(row['low']), 'close': float(row['close']),
                'volume': float(row.get('volume') or 0),
            }
            if candle['high'] < candle['low'] or candle['high'] < max(candle['open'], candle['close']) or candle['low'] > min(candle['open'], candle['close']):
                continue
            if stamp is not None:
                candle['_stamp'] = stamp
            clean.append(candle)
        except (KeyError, TypeError, ValueError):
            continue
    if clean and all('_stamp' in c for c in clean):
        clean.sort(key=lambda c: c['_stamp'], reverse=True)
    for candle in clean:
        candle.pop('_stamp', None)
    if len(clean) < minimum:
        raise ValueError(f'Only {len(clean)} valid candles received; {minimum} are required for the strategy engine.')
    return clean


def fetch_live(symbol, timeframe, outputsize):
    api_key = os.getenv('TWELVE_DATA_API_KEY', '').strip()
    if not api_key:
        raise RuntimeError('Live feed is not configured. Add TWELVE_DATA_API_KEY in Render Environment.')
    response = SESSION.get(TD_BASE, params={
        'symbol': symbol, 'interval': LIVE_INTERVALS[timeframe],
        'outputsize': outputsize, 'apikey': api_key, 'timezone': 'UTC'
    }, timeout=20)
    response.raise_for_status()
    payload = response.json()
    if payload.get('status') == 'error':
        raise ValueError(payload.get('message') or 'Twelve Data request failed.')
    return normalize_candles(payload), 'Twelve Data', {'venue': 'forex', 'interval_seconds': {'1m': 60, '5m': 300, '15m': 900}[timeframe]}


def otc_venue(broker):
    return 'quotex' if broker == 'QUOTEX' else 'otc'


def fetch_otc(symbol, timeframe, outputsize, broker):
    key = os.getenv('OTCHARTS_API_KEY', '').strip()
    if not key:
        raise RuntimeError('OTC feed is not connected yet. Create an OTCharts API key and add OTCHARTS_API_KEY in Render Environment. No broker password or session ID is needed.')
    venue = otc_venue(broker)
    response = SESSION.get(f'{OTC_BASE}/v1/candles', params={
        'venue': venue, 'symbol': symbol, 'tf': OTC_TIMEFRAMES[timeframe], 'limit': outputsize
    }, headers={'Authorization': f'Bearer {key}'}, timeout=20)
    response.raise_for_status()
    payload = response.json()
    candles = normalize_candles(payload, venue=venue)
    return candles, f'OTCharts · {broker} {"OTC"}', {'venue': venue, 'interval_seconds': OTC_TIMEFRAMES[timeframe]}


@app.get('/')
def home():
    return send_from_directory('.', 'index.html')


@app.get('/api/health')
def health():
    return jsonify({'status': 'ok', 'service': 'AYUSH AI BOT', 'utc': datetime.now(timezone.utc).isoformat()})


@app.get('/api/config')
def config():
    return jsonify({
        'status': 'ok',
        'live_configured': bool(os.getenv('TWELVE_DATA_API_KEY', '').strip()),
        'otc_configured': bool(os.getenv('OTCHARTS_API_KEY', '').strip()),
        'otc_provider': 'OTCharts' if os.getenv('OTCHARTS_API_KEY', '').strip() else None,
        'live_supported_timeframes': list(LIVE_INTERVALS),
        'otc_supported_timeframes': list(OTC_TIMEFRAMES),
        'otc_books': {'QUOTEX': 'quotex', 'POCKET OPTION': 'otc'},
        'note': 'OTC candles are read-only third-party data, not an official broker API. No orders are placed.'
    })


@app.get('/api/symbols')
def symbols():
    key = os.getenv('OTCHARTS_API_KEY', '').strip()
    if not key:
        return error('Add OTCHARTS_API_KEY in Render Environment first.', 503)
    broker = request.args.get('broker', 'QUOTEX').upper()
    if broker not in {'QUOTEX', 'POCKET OPTION'}:
        return error('broker must be QUOTEX or POCKET OPTION.')
    venue = otc_venue(broker)
    try:
        response = SESSION.get(f'{OTC_BASE}/v1/symbols', params={'venue': venue}, headers={'Authorization': f'Bearer {key}'}, timeout=20)
        response.raise_for_status()
        payload = response.json()
        return jsonify({'status': 'ok', 'broker': broker, 'venue': venue, 'data': payload})
    except requests.RequestException:
        return error('Could not reach OTC symbol catalogue. Check the API key and provider status.', 502)
    except ValueError:
        return error('OTC symbol catalogue returned invalid JSON.', 502)


@app.get('/api/market-data')
def market_data():
    market = request.args.get('market', 'LIVE').upper()
    broker = request.args.get('broker', 'QUOTEX').upper()
    symbol = request.args.get('symbol', '').strip()
    timeframe = request.args.get('timeframe', '1m').lower()
    outputsize = min(max(request.args.get('outputsize', default=150, type=int), 60), 500)
    if market not in {'LIVE', 'OTC'}:
        return error('market must be LIVE or OTC.')
    if broker not in {'QUOTEX', 'POCKET OPTION'}:
        return error('broker must be QUOTEX or POCKET OPTION.')
    if not SYMBOL_RE.fullmatch(symbol):
        return error('Invalid symbol format.')
    try:
        if market == 'LIVE':
            if timeframe not in LIVE_INTERVALS:
                return error('Twelve Data live candles support 1m, 5m and 15m here. Seconds-based candles are OTC-only.', 422)
            candles, provider, meta = fetch_live(symbol, timeframe, outputsize)
            max_age = {'1m': 240, '5m': 900, '15m': 2700}[timeframe]
        else:
            if timeframe not in OTC_TIMEFRAMES:
                return error('Unsupported OTC timeframe.', 422)
            candles, provider, meta = fetch_otc(symbol, timeframe, outputsize, broker)
            max_age = max(90, meta['interval_seconds'] * 4)
        newest = parse_stamp(candles[0].get('datetime'))
        if newest is None:
            return error('Feed candle timestamps must be valid ISO-8601 or Unix timestamps.', 502)
        age = (datetime.now(timezone.utc).timestamp() - newest)
        if age > max_age or age < -60:
            return error(f'Feed data is stale or timestamp is invalid (candle age {int(age)}s). No signal generated.', 503)
        return jsonify({
            'status': 'ok', 'market': market, 'broker': broker, 'symbol': symbol,
            'timeframe': timeframe, 'provider': provider, 'venue': meta['venue'],
            'source_verified_by_server': True, 'received_at': datetime.now(timezone.utc).isoformat(),
            'values': candles
        })
    except requests.HTTPError as exc:
        code = exc.response.status_code if exc.response is not None else 502
        return error(f'Market provider HTTP error ({code}). Check API key, selected venue and plan access.', 502)
    except requests.RequestException:
        return error('Could not reach the configured market-data provider. Try again later.', 502)
    except RuntimeError as exc:
        return error(str(exc), 503)
    except ValueError as exc:
        return error(str(exc), 502)
    except Exception:
        app.logger.exception('Unexpected market data error')
        return error('Unexpected backend error. Check Render logs.', 500)


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.getenv('PORT', '10000')))
