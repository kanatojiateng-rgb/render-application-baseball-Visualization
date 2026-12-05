from flask import Flask, render_template, request, jsonify
import pandas as pd
import json

app = Flask(__name__)

TEAM_MAP = {
    "hanshin": ["阪神タイガース", "阪神タイガース*"],
    "giants": ["読売ジャイアンツ", "読売ジャイ*"],
    "yakult": ["東京ヤクルトスワローズ", "東京ヤクルト*"],
    "carp": ["広島東洋カープ", "広島東洋カープ*"],
    "dena": ["横浜DeNAベイスターズ", "横浜ベイスターズ", "横浜ベイスターズ*"],
    "chunichi": ["中日ドラゴンズ", "中日ドラゴンズ*"],
    "hawks": ["福岡ソフトバンクホークス", "福岡ソフトバンク*"],
    "fighters": ["北海道日本ハムファイターズ"],
    "marines": ["千葉ロッテマリーンズ", "千葉ロッテ*"],
    "lions": ["埼玉西武ライオンズ", "埼玉西武*"],
    "eagles": ["東北楽天ゴールデンイーグルス", "東北楽天*"],
    "buffaloes": ["オリックスバファローズ", "オリックス*"],
}

EXCLUDE_COLUMNS = ['年度', 'チーム', '選手', '選手名', '投　手',
                   'Unnamed: 2', 'Unnamed: 16', '選手ID', '背番号']
INVALID_NAMES = ['', '*', '+', '選手', '選手名', 'nan', '年度', '投手', '選手を選択']


def get_csv_by_type(player_type):
    if player_type == 'pitcher':
        return 'pitcher_data_with_id.csv'
    return 'batter_data_with_id.csv'


def read_csv_with_id(player_type):
    df = pd.read_csv(get_csv_by_type(player_type), encoding='UTF-8',
                     dtype={'選手ID': str})
    df['年度'] = pd.to_numeric(df['年度'], errors='coerce')
    for col in df.columns:
        if 'チーム' in col:
            df[col] = df[col].astype(str).str.strip().str.replace('*', '', regex=False)
    return df


def player_col_of(df):
    for c in ('投　手', '選手', '選手名'):
        if c in df.columns:
            return c
    return df.columns[2]


def team_col_of(df):
    return [c for c in df.columns if 'チーム' in c][0]


def add_key(df, player_col):
    """選手IDがあればID、無ければ「名前:○○」をキーにする"""
    name = df[player_col].astype(str).str.strip()
    df['_key'] = df['選手ID'].where(df['選手ID'].notna(), None)
    df['_key'] = df['_key'].fillna('名前:' + name)
    return df


def fix_innings(df):
    """投球回の小数部（Unnamed: 16）を足し込む"""
    if '投球回' in df.columns and 'Unnamed: 16' in df.columns:
        frac = pd.to_numeric(df['Unnamed: 16'], errors='coerce').fillna(0)
        df['投球回'] = pd.to_numeric(df['投球回'], errors='coerce').fillna(0) + frac * (10 / 3)
    return df


@app.route('/')
def index():
    df = read_csv_with_id('batter')
    analysis_items = [c for c in df.columns if c not in EXCLUDE_COLUMNS]
    year_list = sorted(df['年度'].dropna().astype(int).unique().tolist())
    return render_template('index.html', items=analysis_items, years=year_list)


@app.route('/get_players', methods=['GET'])
def get_players():
    team_ids = request.args.getlist('team_ids')
    start_year = int(request.args.get('start_year', 2005))
    end_year = int(request.args.get('end_year', 2026))
    player_type = request.args.get('player_type', 'batter')

    if not team_ids:
        return jsonify([])

    try:
        df = read_csv_with_id(player_type)
        team_col = team_col_of(df)
        player_col = player_col_of(df)
        df = add_key(df, player_col)
        df['_name'] = df[player_col].astype(str).str.strip()
        df = df[~df['_name'].isin(INVALID_NAMES)]

        # 打者一覧で「投手を最後に」並べるための投手キー
        pitcher_keys_by_team = {}
        if player_type == 'batter':
            pdf = read_csv_with_id('pitcher')
            pteam = team_col_of(pdf)
            pdf = add_key(pdf, player_col_of(pdf))

        players_with_teams = []
        for team_id in team_ids:
            team_names = TEAM_MAP.get(team_id, [])
            if not team_names:
                continue
            names = [n.replace('*', '') for n in team_names]

            tdf = df[df[team_col].isin(names)
                     & (df['年度'] >= start_year) & (df['年度'] <= end_year)]
            tdf = tdf.sort_values('年度')

            g = (tdf.groupby('_key')
                    .agg(name=('_name', 'last'),
                         first=('年度', 'min'), last=('年度', 'max'))
                    .reset_index())
            if g.empty:
                continue

            # 同じ表示名が複数いるときだけ年度を付けて区別
            dup = g['name'].duplicated(keep=False)
            g['label'] = g['name']
            g.loc[dup, 'label'] = (g.loc[dup, 'name'] + '（'
                                   + g.loc[dup, 'first'].astype(int).astype(str) + '〜'
                                   + g.loc[dup, 'last'].astype(int).astype(str) + '）')

            if player_type == 'batter':
                sub = pdf[pdf[pteam].isin(names)
                          & (pdf['年度'] >= start_year) & (pdf['年度'] <= end_year)]
                g['_p'] = g['_key'].isin(set(sub['_key']))
                g = g.sort_values('_p', kind='stable')

            players = [{'id': r['_key'], 'name': r['label']} for _, r in g.iterrows()]
            players_with_teams.append({
                'team_name': team_names[0],
                'player_list': [p['name'] for p in players],
                'players': players,
            })

        return jsonify(players_with_teams)

    except Exception as e:
        print(f"エラー発生: {e}")
        return jsonify([])


@app.route('/analyze', methods=['POST'])
def analyze():
    selected_players = request.form.getlist('players')   # 選手ID（または 名前:○○）
    selected_items = request.form.getlist('items')
    player_type = request.form.get('player_type', 'batter')

    if len(selected_items) > 2:
        return "分析項目は２つまで選択してください"

    start_year = int(request.form.get('start_year', 2005))
    end_year = int(request.form.get('end_year', 2026))
    if start_year > end_year:
        return "開始年度は終了年度以下にしてください"

    df = read_csv_with_id(player_type)
    if player_type == 'pitcher':
        df = fix_innings(df)

    team_col = team_col_of(df)
    player_col = player_col_of(df)
    df = add_key(df, player_col)

    filtered_df = df[df['_key'].isin(selected_players)
                     & (df['年度'] >= start_year)
                     & (df['年度'] <= end_year)].sort_values('年度')

    # 凡例用: キー → 最新の名前
    display = (filtered_df.groupby('_key')[player_col].last()
                          .astype(str).str.strip().to_dict())

    datasets = []
    all_years = [str(y) for y in range(start_year, end_year + 1)]

    for key in selected_players:
        this_player_df = filtered_df[filtered_df['_key'] == key]
        if this_player_df.empty:
            continue
        player = display.get(key, key)

        data_by_item = {it: [] for it in selected_items}
        team_list_data = []

        for y_str in all_years:
            y = int(y_str)
            year_df = this_player_df[this_player_df['年度'] == y].copy()

            if not year_df.empty:
                team_list_data.append(str(year_df[team_col].iloc[0]))
                for an_item in selected_items:
                    csv_item = an_item
                    if player_type == 'pitcher' and an_item == '試合' and '登板' in year_df.columns:
                        csv_item = '登板'
                    year_df[csv_item] = (year_df[csv_item].astype(str).str.strip()
                                         .str.replace('---', '0').str.replace('-', '0'))
                    year_df[csv_item] = pd.to_numeric(year_df[csv_item], errors='coerce').fillna(0)

                    if an_item in ["打率", "出塁率", "長打率", "OPS", "防御率", "勝率"]:
                        value = year_df[csv_item].mean()
                    else:
                        value = year_df[csv_item].sum()
                    data_by_item[an_item].append(float(value) if pd.notna(value) else 0.0)
            else:
                team_list_data.append("")
                for an_item in selected_items:
                    data_by_item[an_item].append(0.0)

        for index, current_item in enumerate(selected_items):
            datasets.append({
                'label': f"{player} ({current_item})",
                'data': data_by_item[current_item],
                'teamList': team_list_data,
                'item': current_item,
                'type': 'line' if index == 1 else 'bar',
                'fill': False,
                'tension': 0.1,
            })

    return render_template('analysis.html',
                           item=selected_items,
                           items_json=json.dumps(selected_items, ensure_ascii=False),
                           labels=json.dumps(all_years),
                           datasets=json.dumps(datasets))


@app.route('/get_items', methods=['GET'])
def get_items():
    player_type = request.args.get('player_type', 'batter')
    try:
        df = read_csv_with_id(player_type)
        return jsonify([c for c in df.columns if c not in EXCLUDE_COLUMNS])
    except Exception as e:
        print(f"項目取得エラー: {e}")
        return jsonify([])


if __name__ == '__main__':
    app.run(debug=True)