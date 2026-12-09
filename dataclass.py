# 難易度表やdb周り
import pickle
import json
import gzip
import bz2
import glob
import datetime
import os
import tempfile
from contextlib import contextmanager
import re
import sqlite3
import tomllib
from pathlib import Path
import pandas as pd
import copy
import webbrowser, urllib
from config import Config
from collections import defaultdict
import traceback

import logging, logging.handlers
os.makedirs('log', exist_ok=True)
logger = logging.getLogger(__name__)
logger.setLevel(logging.DEBUG)
hdl = logging.handlers.RotatingFileHandler(
    f'log/{os.path.basename(__file__).split(".")[0]}.log',
    encoding='utf-8',
    maxBytes=1024*1024*2,
    backupCount=1,
)
hdl.setLevel(logging.DEBUG)
hdl_formatter = logging.Formatter('%(asctime)s %(filename)s:%(lineno)5d %(funcName)s() [%(levelname)s] %(message)s')
hdl.setFormatter(hdl_formatter)
logger.addHandler(hdl)
class DiffTable:
    """難易度表管理用クラス。table以下のgzfileのパースも行う。
    """
    def __init__(self):
        self.difftable = {}
        self.songtable = {}
        self.table_names = []
        self.tables = []
        self.nglist = ['BMS Search'] # 読まないテーブル一覧。名前を登録する。
        self.config = None
        
        # デフォルト設定で初期化を試行
        try:
            self.set_config()
        except Exception as e:
            logger.error(traceback.format_exc())
            print(f"DiffTable初期化警告: {e}")
            # 初期化に失敗しても空の状態で続行
    
    def set_config(self, config=None):
        """設定ファイルを読み込み、各dbfileのパスを更新する。

        Args:
            config (Config, optional): config情報。 Defaults to Config().
        """
        if config is None:
            try:
                from config import Config
                config = Config()
            except Exception as e:
                logger.error(traceback.format_exc())
                print(f"デフォルトConfig作成エラー: {e}")
                return
        
        self.config = config
        self.nglist = list(set(['BMS Search'] + getattr(config, 'difftable_nglist', [])))

        if getattr(config, 'player_mode', 'beatoraja') == 'bmz':
            self.parse_bmz_database()
            return
        
        # oraja_pathが設定されていない場合は空の状態で初期化
        if not hasattr(config, 'oraja_path') or not config.oraja_path:
            print("oraja_pathが設定されていません。空の難易度表で初期化します。")
            self.table_names = []
            self.tables = []
            self.difftable = {}
            self.songtable = {}
            return

        try:
            self.parse_bmtfiles()
            self.update_tables()
        except Exception as e:
            logger.error(traceback.format_exc())
            print(f"難易度表パースエラー: {e}")
            # エラーが発生しても空の状態で続行
            self.table_names = []
            self.tables = []
            self.difftable = {}
            self.songtable = {}

    def parse_bmz_database(self):
        """BMZ Playerのlibrary.dbから難易度表を構築する。"""
        library_db = os.path.join(self.config.oraja_path, 'data', 'library.db')
        if not os.path.exists(library_db):
            self.table_names = []
            self.tables = []
            self.difftable = {}
            self.songtable = {}
            return

        difftable = defaultdict(list)
        songtable = {}
        with self._connect_readonly(library_db) as conn:
            tables = conn.execute(
                'SELECT id, name, symbol FROM difficulty_tables ORDER BY id'
            ).fetchall()
            self.table_names = sorted({row[1] for row in tables})
            self.tables = [
                {'id': row[0], 'name': row[1], 'symbol': row[2]}
                for row in tables if row[1] not in self.nglist
            ]
            enabled_ids = [table['id'] for table in self.tables]
            if enabled_ids:
                placeholders = ','.join('?' for _ in enabled_ids)
                rows = conn.execute(
                    f'''SELECT e.sha256, e.md5, e.title, e.level, t.symbol
                        FROM difficulty_table_entries e
                        JOIN difficulty_tables t ON t.id = e.table_id
                        WHERE e.table_id IN ({placeholders})''',
                    enabled_ids,
                )
                for sha256, md5, title, level, symbol in rows:
                    difficulty = f'{symbol}{level}' if symbol else str(level)
                    for hash_value in (sha256, md5):
                        if hash_value and difficulty not in difftable[hash_value]:
                            difftable[hash_value].append(difficulty)
                            songtable[hash_value] = (difficulty, title)
        self.difftable = difftable
        self.songtable = songtable
        print(f'BMZ難易度表辞書を構築しました (楽曲数: {len(songtable)})')

    @staticmethod
    def _connect_readonly(dbpath):
        return sqlite3.connect(f'{Path(dbpath).resolve().as_uri()}?mode=ro', uri=True)

    def parse_gzfile_to_json(self, filepath) -> json:
        """bmt(gz)ファイルからjsonへパース

        Args:
            filepath (str): 入力ファイルのパス

        Returns:
            json: パース結果
        """
        with gzip.open(filepath, 'rt', encoding='utf-8') as f:
            return json.load(f)

    def parse_bmtfiles(self):
        """bmtファイルをパースして難易度表データを構築"""
        if not self.config or not self.config.oraja_path:
            print("設定が不正です。難易度表をパースできません。")
            self.tables = []
            self.table_names = []
            return
        
        tables = [] 
        table_names = []
        
        # tableディレクトリの存在確認
        table_dir = os.path.join(self.config.oraja_path, 'table')
        if not os.path.exists(table_dir):
            print(f"難易度表ディレクトリが見つかりません: {table_dir}")
            self.tables = []
            self.table_names = []
            return
        
        # bmtファイルを検索してパース
        bmt_pattern = os.path.join(table_dir, '*.bmt')
        bmt_files = glob.glob(bmt_pattern)
        
        if not bmt_files:
            print(f"bmtファイルが見つかりません: {bmt_pattern}")
        
        for f in bmt_files:
            try:
                tmp = self.parse_gzfile_to_json(f)
                table_name = tmp.get('name', 'Unknown')
                
                # BMS Searchは常に除外
                if 'BMS Search' not in table_name:
                    table_names.append(table_name)
                
                # nglistに含まれていない場合のみ追加
                if table_name not in self.nglist:
                    tables.append(tmp)
                    print(f"難易度表を読み込み: {table_name}")
                else:
                    print(f"難易度表をスキップ: {table_name} (nglistに含まれています)")
                    
            except Exception as e:
                logger.error(traceback.format_exc())
                print(f"bmtファイル読み込みエラー ({f}): {e}")
                continue
        
        self.tables = tables
        self.table_names = sorted(list(set(table_names)))  # 重複を除去してソート
        print(f"合計 {len(self.table_names)} 個の難易度表を認識しました")

    def add_nglist(self, ng:list):
        assert(type(ng) == list)
        for name in ng:
            if name not in self.nglist:
                self.nglist.append(name)
        # 再パースして更新
        if self.config:
            self.parse_bmtfiles()
            self.update_tables()

    def update_tables(self):
        print(f'難易度表管理用dictを更新します')
        songtable = {} # hash to (difficulty,title)
        difftable = defaultdict(list)

        for t in self.tables:
            try:
                for f in t.get('folder', []):
                    for song in f.get('songs', []):
                        md5 = song.get('sha256') or song.get('md5')
                        if md5:  # md5/sha256が存在する場合のみ処理
                            difftable[md5].append(f.get('name', 'Unknown'))
                            songtable[md5] = (f.get('name', 'Unknown'), song.get('title', 'Unknown'))
            except Exception as e:
                logger.error(traceback.format_exc())
                print(f"難易度表処理エラー: {e}")
                continue
                
        self.songtable = songtable
        self.difftable = difftable
        print(f"難易度表辞書を構築しました (楽曲数: {len(songtable)})")

    def search_from_hash(self, hash:str) -> list:
        return self.difftable.get(hash) or []

class OneResult: 
    def __init__(self, title=None, difficulties=None
                 ,one_difficulty=None
                 ,score=None, pre_score=0
                 ,bp=None, pre_bp=999999
                 ,lamp=None, pre_lamp = 0
                 ,score_rate=None, date=None, judge=None, sha256=None, length=None, notes=None
                 ,option='?'
                ):
        self.title = title
        self.difficulties = difficulties
        self.one_difficulty = one_difficulty
        self.score = score
        self.pre_score = pre_score
        self.bp = bp
        self.pre_bp = pre_bp
        self.lamp = lamp
        self.pre_lamp = pre_lamp
        self.score_rate = score_rate
        self.date = date
        self.judge = judge
        self.sha256 = sha256
        self.option = option or '?'
        try:
            self.length = float(length/1000)
        except Exception:
            self.length = None

        self.notes = notes 
        self.density = self.notes / self.length if (self.notes is not None) and (self.length is not None) else None

    def __eq__(self, other):
        if not isinstance(other, OneResult):
            return NotImplemented
        return (self.title == other.title) and (self.sha256 == other.sha256) and (self.score == other.score) and (self.bp == other.bp) and (self.lamp == other.lamp) and (self.date == other.date)
    
    def __lt__(self, other):
        if not isinstance(other, OneResult):
            return NotImplemented
        return self.date < other.date
    
    def __add__(self, other):
        if not isinstance(other, OneResult):
            return NotImplemented
        ret = OneResult()
        ret.lamp = max(self.lamp, other.lamp)
        ret.bp = min(self.bp, other.bp)
        ret.pre_bp = max(self.pre_bp, other.pre_bp)
        ret.pre_lamp = min(self.pre_lamp, other.pre_lamp)
        ret.pre_score = min(self.pre_score, other.pre_score)
        ret.score = max(self.score, other.score)
        ret.score_rate = max(self.score_rate, other.score_rate)
        ret.judge = other.judge if other.score > self.score else self.judge
        ret.sha256 = self.sha256
        ret.title = self.title
        ret.difficulties = self.difficulties
        ret.one_difficulty = self.one_difficulty
        ret.date = self.date
        ret.notes = self.notes
        ret.option = getattr(other, 'option', '?') if other.score > self.score else getattr(self, 'option', '?')
        ret.length = self.length
        ret.density = self.density
        return ret



    def disp(self):
        print(f"title:{self.title}", end=',')
        print(f"difficulties:{self.difficulties}", end=',')
        print(f"lamp:{self.lamp}, score:{self.score} ({self.score_rate}%)", end=',')
        print(f"bp:{self.bp}", end=',')
        print(f"notes:{self.notes}, density={self.density:.2f}, ", end=',')
        print(f"option:{getattr(self, 'option', '?')}", end=',')
        print(f"judge:{list(map(int, self.judge))}", end=',')
        print(f"date:{datetime.datetime.fromtimestamp(self.date)}, ", end=',')
        print(f"sha256:{self.sha256[:10]}")
        logger.info(f"title:{self.title}, difficulties:{self.difficulties}, lamp:{self.lamp}, score:{self.score} ({self.score_rate}%), bp:{self.bp}, notes:{self.notes}, density={self.density:.2f}, date:{datetime.datetime.fromtimestamp(self.date)}")

    def to_dataframe(self) -> pd.DataFrame:
        out = {}
        out['title']     = self.title
        out['sha256']    = self.sha256
        out['lamp']      = self.lamp
        out['score']     = self.score if type(self.score)==int else self.score.item()
        out['bp']        = self.bp if type(self.bp)==int else self.bp.item()
        out['pre_lamp']  = self.pre_lamp if type(self.pre_lamp)==int else self.pre_lamp.item()
        out['pre_score'] = self.pre_score if type(self.pre_score)==int else self.pre_score.item()
        out['pre_bp']    = self.pre_bp if type(self.pre_bp)==int else self.pre_bp.item()
        out['notes']     = self.notes if type(self.notes)==int else self.notes.item()
        out['pg']        = self.judge[0]
        out['gr']        = self.judge[1]
        out['gd']        = self.judge[2]
        out['bd']        = self.judge[3]
        out['pr']        = self.judge[4]
        out['ms']        = self.judge[5]
        out['date']      = self.date
        return pd.DataFrame(out, index=[0])
    
    def is_valid(self):
        return (self.title is not None) and (self.judge is not None) and (self.sha256 is not None)

class ManageResults:
    """OneResultの配列を管理するクラス。xml出力とかもやる。
    """
    def __init__(self):
        logger.info('created')
        self.all_results = [] # oraja_helperで記録した全てのログ。orhファイルへの保存対象。
        self.today_results = [] # resultsに対して日付でフィルタリングしたもの
        self.today_updates = {} # resultsは全て記録するが、こちらは同じ曲ならマージする
        self.start_time = datetime.datetime.now()
        self.playtime = datetime.timedelta(seconds=0)
        self.play_end_metrics_received = False
        self.play_end_notes = 0
        self.play_end_notes_month = 0
        self.play_end_judge = [0, 0, 0, 0, 0, 0]
        self.play_end_playcount = 0
        self.play_end_playtime = datetime.timedelta(seconds=0)
        self.notes = 0
        self.config = None
        self.load()
        self.save()

    def set_config(self, config:Config):
        """設定ファイルを読み込み、各dbfileのパスを更新する。

        Args:
            config (Config, optional): config情報。 Defaults to Config().
        """
        logger.info('config updated')
        self.config = config
        self.db_songdata     = os.path.join(self.config.oraja_path, 'songdata.db')
        self.db_songinfo     = os.path.join(self.config.oraja_path, 'songinfo.db')
        self.db_score        = os.path.join(self.config.player_path, 'score.db')
        self.db_scorelog     = os.path.join(self.config.player_path, 'scorelog.db')
        self.db_scoredatalog = os.path.join(self.config.player_path, 'scoredatalog.db')
        self.init_today_results()
        self.update_stats()

    def save(self):
        """self.all_resultsをファイルに保存する
        """
        logger.info(f"number of results: {len(self.all_results)}")
        with bz2.BZ2File('playlog.orh', 'wb', compresslevel=9) as f:
            pickle.dump(self.all_results, f)

    def load(self):
        try:
            with bz2.BZ2File('playlog.orh', 'rb', compresslevel=9) as f:
                self.all_results = pickle.load(f)
        except:
            logger.error(traceback.format_exc())

    def init_today_results(self):
        """起動時の初回登録用メソッド。self.all_resultsからtoday_results/updatesに条件を満たすものを登録する
        """
        self.today_results = []
        self.today_updates = {}
        for r in self.all_results:
            if r.is_valid():
                if r.date > int(self.start_time.timestamp()) - self.config.autoload_offset*3600:
                    if r not in self.today_results:
                        self.today_results.append(r)
                    if r.sha256 not in self.today_updates.keys():
                        self.today_updates[r.sha256] = r
                    else:
                        self.today_updates[r.sha256] += r

    def update_stats(self):
        """統計情報(ノーツ数やスコアレート)を更新
        """
        sum_judge = [0, 0, 0, 0, 0, 0]
        # offsetの条件を満たすものだけ抽出

        for r in self.today_results:
            for i in range(6):
                sum_judge[i] += r.judge[i]
        self.score_rate = 0 # total
        result_notes = sum_judge[0]+sum_judge[1]+sum_judge[2]+sum_judge[3]+sum_judge[4]
        self.notes = result_notes
        self.notes_month = 0
        play_end_notes_month_base = 0
        play_end_cutoff = datetime.datetime.fromtimestamp(
            int(self.start_time.timestamp()) - self.config.autoload_offset*3600
        ) if self.config is not None else None
        for r in reversed(self.all_results):
            result_date = datetime.datetime.fromtimestamp(r.date)
            if (result_date.month == self.start_time.month) and (result_date.year == self.start_time.year):
                for i in range(5):
                    result_note = r.judge[i]
                    self.notes_month += result_note
                    if play_end_cutoff is not None and result_date <= play_end_cutoff:
                        play_end_notes_month_base += result_note
        if result_notes > 0:
            self.score_rate = 100*(sum_judge[0]*2+sum_judge[1]) / result_notes / 2
        if self.play_end_metrics_received:
            self.notes = self.play_end_notes
            self.notes_month = play_end_notes_month_base + self.play_end_notes_month
            if self.play_end_notes > 0:
                self.score_rate = 100*(self.play_end_judge[0]*2+self.play_end_judge[1]) / self.play_end_notes / 2
            else:
                self.score_rate = 0
            self.playcount = self.play_end_playcount
            self.playtime = self.play_end_playtime
        else:
            self.playcount = len(self.today_results)

    def add_play_end_metrics(self, notes:int, elapsed_seconds:int, date:int=None, judge:list=None):
        """named pipeで受けたプレー終了メトリクスを統計用に登録する"""
        result_date = datetime.datetime.fromtimestamp(date or int(datetime.datetime.now().timestamp()))
        if result_date <= datetime.datetime.fromtimestamp(int(self.start_time.timestamp()) - self.config.autoload_offset*3600):
            return
        self.play_end_metrics_received = True
        add_notes = max(0, int(notes))
        self.play_end_notes += add_notes
        self.play_end_playcount += 1
        if judge is not None:
            for i in range(min(6, len(judge))):
                self.play_end_judge[i] += max(0, int(judge[i]))
        if (result_date.month == self.start_time.month) and (result_date.year == self.start_time.year):
            self.play_end_notes_month += add_notes
        self.play_end_playtime += datetime.timedelta(seconds=max(0, int(elapsed_seconds)))
        self.update_stats()

    def merge_results(self, pre:OneResult, new:OneResult) -> OneResult:
        if (pre.sha256 != new.sha256):
            print('hash mismatch!, ', pre.sha256, new.sha256)
            return None
        if (not pre.is_valid() or not new.is_valid()):
            print('invalid data!', pre.is_valid(), new.is_valid())
            return None
        ret = OneResult()
        ret.lamp = max(pre.lamp, new.lamp)
        ret.bp = min(pre.bp, new.bp)
        ret.pre_bp = max(pre.pre_bp, new.pre_bp)
        ret.pre_lamp = min(pre.pre_lamp, new.pre_lamp)
        ret.pre_score = min(pre.pre_score, new.pre_score)
        ret.score = max(pre.score, new.score)
        ret.score_rate = max(pre.score_rate, new.score_rate)
        ret.judge = new.judge if new.score > pre.score else pre.judge
        print(type(new.judge), type(pre.judge), type(ret.judge))
        ret.sha256 = pre.sha256
        return ret

    def find_near_duplicate_result(self, result:OneResult, seconds:int=300):
        """DB監視とnamed pipeの二重受信で同じリザルトを重複登録しないための近接判定。"""
        if not result or not result.is_valid():
            return None
        for registered in reversed(self.all_results):
            if not registered.is_valid():
                continue
            if registered.sha256 != result.sha256:
                continue
            if registered.score != result.score:
                continue
            if registered.lamp != result.lamp:
                continue
            if abs(int(registered.date) - int(result.date)) <= seconds:
                return registered
        return None

    def rebuild_today_results(self):
        self.today_results = []
        self.today_updates = {}
        for registered in self.all_results:
            if not registered.is_valid():
                continue
            if registered.date > int(self.start_time.timestamp()) - self.config.autoload_offset*3600:
                self.today_results.append(registered)
                if registered.sha256 not in self.today_updates:
                    self.today_updates[registered.sha256] = registered
                else:
                    self.today_updates[registered.sha256] += registered

    def add_result(self, result:OneResult, replace_duplicate:bool=False):
        """parse後のリザルトを受け取り、本クラス内の配列に登録する。
        all_resultsには全て登録、today_resultsとupdatesにはオフセット条件を満たすもののみ追加。

        Args:
            result (OneResult): _description_
            replace_duplicate (bool, optional): 近接重複がある場合、新しいresultで置き換える。
        """
        logger.info(f"add_result() called. title:{result.title}")
        duplicate = self.find_near_duplicate_result(result)
        if duplicate is not None:
            logger.info(
                f"near duplicate result skipped. title:{result.title}, "
                f"sha256:{result.sha256[:10]}, score:{result.score}, replace:{replace_duplicate}"
            )
            if replace_duplicate:
                # 同一プレイの再受信。更新前の値は最初の登録から引き継ぐ。
                result.pre_lamp = duplicate.pre_lamp
                result.pre_score = duplicate.pre_score
                result.pre_bp = duplicate.pre_bp
                if duplicate in self.all_results:
                    self.all_results[self.all_results.index(duplicate)] = result
                self.rebuild_today_results()
                return True
            return False
        if result not in self.all_results:
            self.all_results.append(result)
            logger.debug(f"all_results updated! -> len:{len(self.all_results)}")
        if result.date > int(self.start_time.timestamp()) - self.config.autoload_offset*3600:
            logger.debug(f"offset check passed")
            if result not in self.today_results:
                self.today_results.append(result)
                logger.debug(f"today_results updated! -> len:{len(self.today_results)}")
            if result.sha256 not in self.today_updates.keys():
                self.today_updates[result.sha256] = result
            else:
                self.today_updates[result.sha256] += result
        return True

    def remove_result(self, result:OneResult):
        """指定したリザルトを管理対象から取り除く。"""
        if result in self.all_results:
            self.all_results.remove(result)
        if result in self.today_results:
            self.today_results.remove(result)
            self.today_updates = {}
            for today_result in self.today_results:
                if today_result.sha256 not in self.today_updates:
                    self.today_updates[today_result.sha256] = today_result
                else:
                    self.today_updates[today_result.sha256] += today_result

    def write_history_xml(self, outfile='history.xml'):
        with open(outfile, 'w', encoding='utf-8') as f:
            f.write(f'<?xml version="1.0" encoding="utf-8"?>\n')
            f.write("<Items>\n")
            f.write(f"    <date>{self.start_time.year}/{self.start_time.month:02d}/{self.start_time.day:02d}</date>\n")
            f.write(f'    <notes>{self.notes}</notes>\n')
            f.write(f'    <notes_month>{self.notes_month}</notes_month>\n')
            f.write(f'    <total_score_rate>{self.score_rate:.2f}</total_score_rate>\n')
            f.write(f'    <playcount>{self.playcount}</playcount>\n')
            # f.write(f'    <last_notes>{self.last_notes}</last_notes>\n')
            if self.playtime.seconds == 0:
                f.write(f'    <playtime>0</playtime>\n') # HTML側で処理しやすくしている
                f.write(f'    <pace>0</pace>\n')
            else:
                f.write(f'    <playtime>{str(self.playtime).split(".")[0]}</playtime>\n')
                f.write(f'    <pace>{int(3600*self.notes/self.playtime.seconds)}</pace>\n')

            for r in self.today_results:
                if not r.is_valid():
                    logger.debug(f"invalid data! skipped")
                    continue
                title_esc = r.title.replace('&', '&amp;').replace('<','&lt;').replace('>','&gt;').replace('"','&quot;').replace("'",'&apos;')
                f.write(f'    <Result>\n')
                # f.write(f'        <lv>{r.difficulties[0]}</lv>\n')
                f.write(f'        <lv>{",".join(r.difficulties)}</lv>\n')
                f.write(f'        <title>{title_esc}</title>\n')
                f.write(f'        <lamp>{r.lamp}</lamp>\n')
                f.write(f'        <pre_lamp>{r.pre_lamp}</pre_lamp>\n')
                f.write(f'        <score>{r.score}</score>\n')
                f.write(f'        <pre_score>{r.pre_score}</pre_score>\n')
                f.write(f'        <bp>{r.bp}</bp>\n')
                f.write(f'        <pre_bp>{r.pre_bp}</pre_bp>\n')
                if r.pre_score > 0:
                    f.write(f'        <diff_score>{r.score-r.pre_score:+}</diff_score>\n')
                else: # 初プレイ時は空白
                    f.write(f'        <diff_score></diff_score>\n')
                if r.pre_bp < 100000:
                    f.write(f'        <diff_bp>{r.bp-r.pre_bp:+}</diff_bp>\n')
                else: # 初プレイ時は空白
                    f.write(f'        <diff_bp></diff_bp>\n')
                f.write(f'        <score_rate>{float(r.score_rate):.2f}</score_rate>\n')
                f.write(f'        <timestamp>{datetime.datetime.fromtimestamp(r.date)}</timestamp>\n')
                f.write('    </Result>\n')
            f.write("</Items>\n")

    @staticmethod
    @contextmanager
    def _atomic_xml_output(outfile):
        target = Path(outfile)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=target.parent,
                prefix=f".{target.name}.", suffix=".tmp", delete=False,
            ) as stream:
                temporary = Path(stream.name)
                yield stream
            os.replace(temporary, target)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def write_updates_xml(self, outfile='updates.xml'):
        with self._atomic_xml_output(outfile) as f:
            f.write(f'<?xml version="1.0" encoding="utf-8"?>\n')
            f.write("<Items>\n")
            f.write(f"    <date>{self.start_time.year}/{self.start_time.month:02d}/{self.start_time.day:02d}</date>\n")
            f.write(f'    <notes>{self.notes}</notes>\n')
            f.write(f'    <notes_month>{self.notes_month}</notes_month>\n')
            f.write(f'    <total_score_rate>{self.score_rate:.2f}</total_score_rate>\n')
            f.write(f'    <playcount>{self.playcount}</playcount>\n')
            # f.write(f'    <last_notes>{self.last_notes}</last_notes>\n')
            if self.playtime.seconds == 0:
                f.write(f'    <playtime>0</playtime>\n') # HTML側で処理しやすくしている
                f.write(f'    <pace>0</pace>\n')
            else:
                f.write(f'    <playtime>{str(self.playtime).split(".")[0]}</playtime>\n')
                f.write(f'    <pace>{int(3600*self.notes/self.playtime.seconds)}</pace>\n')

            for r in list(self.today_updates.values()):
                if not r.is_valid():
                    logger.debug(f"invalid data! skipped")
                    continue
                title_esc = r.title.replace('&', '&amp;').replace('<','&lt;').replace('>','&gt;').replace('"','&quot;').replace("'",'&apos;')
                f.write(f'    <Result>\n')
                # f.write(f'        <lv>{r.difficulties[0]}</lv>\n')
                f.write(f'        <lv>{",".join(r.difficulties)}</lv>\n')
                f.write(f'        <title>{title_esc}</title>\n')
                f.write(f'        <lamp>{r.lamp}</lamp>\n')
                f.write(f'        <pre_lamp>{r.pre_lamp}</pre_lamp>\n')
                f.write(f'        <score>{r.score}</score>\n')
                f.write(f'        <pre_score>{r.pre_score}</pre_score>\n')
                f.write(f'        <bp>{r.bp}</bp>\n')
                f.write(f'        <pre_bp>{r.pre_bp}</pre_bp>\n')
                if r.pre_score > 0:
                    f.write(f'        <diff_score>{r.score-r.pre_score:+}</diff_score>\n')
                else: # 初プレイ時は空白
                    f.write(f'        <diff_score></diff_score>\n')
                if r.pre_bp < 100000:
                    f.write(f'        <diff_bp>{r.bp-r.pre_bp:+}</diff_bp>\n')
                else: # 初プレイ時は空白
                    f.write(f'        <diff_bp></diff_bp>\n')
                f.write(f'        <score_rate>{float(r.score_rate):.2f}</score_rate>\n')
                f.write(f'        <timestamp>{datetime.datetime.fromtimestamp(r.date)}</timestamp>\n')
                f.write('    </Result>\n')
            f.write("</Items>\n")

    def tweet_summary(self, walkure_rating=None):
        """本日の統計情報をツイートする
        """
        target_results = []
        for i,r in enumerate(self.all_results):
            if r.date > int(self.start_time.timestamp()) - self.config.autoload_offset*3600:
                target_results = self.all_results[i:]
                break

        sum_judge = [0, 0, 0, 0, 0, 0]
        for r in target_results:
            for i in range(6):
                sum_judge[i] += r.judge[i]
        score_rate = 0 # total
        notes = sum_judge[0]+sum_judge[1]+sum_judge[2]+sum_judge[3]+sum_judge[4]
        if (notes) > 0:
            score_rate = 100*(sum_judge[0]*2+sum_judge[1]) / (sum_judge[0]+sum_judge[1]+sum_judge[2]+sum_judge[3]+sum_judge[4]) / 2
        pace = int(3600*self.notes/self.playtime.seconds) if self.playtime.seconds > 0 else 0
        ontime = datetime.datetime.now() - self.start_time
        msg = f"plays:{len(target_results):,}, notes: {notes:,}, {score_rate:.2f}%\n"
        msg += f"({self.start_time.year}/{self.start_time.month:02d}: {self.notes_month:,})\n"
        if self.config.enable_judge: # 判定内訳表示
            msg += f"(PG:{sum_judge[0]:,}, GR:{sum_judge[1]:,}, GD: {sum_judge[2]:,}, BD: {sum_judge[3]:,}, PR:{sum_judge[4]:,}, MISS:{sum_judge[5]:,})\n"
        if pace > 0:
            msg += f"uptime: {str(ontime).split('.')[0]}, playtime: {str(self.playtime).split('.')[0]}, pace: {pace:,}notes/h\n"
        else:
            msg += f"uptime: {str(ontime).split('.')[0]}\n"
        if self.config.enable_tweet_walkure_rating and walkure_rating is not None:
            msg += f"発狂BMS: ★{walkure_rating:.2f}\n"
        # フォルダごとのランプ更新数
        if self.config.enable_folder_updates:
            lamps = ['', '', '', '', 'E', 'C', 'H', 'EXH', 'FC', 'P', 'MAX']
            folder_updates = {}
            for k in self.today_updates.keys():
                r = self.today_updates[k]
                if r.lamp >= 4 and r.lamp > r.pre_lamp: # 更新した曲
                    for d in r.difficulties:
                        if d not in folder_updates.keys():
                            folder_updates[d] = [0]*11
                        folder_updates[d][r.lamp] += 1

            def sort_key(s):
                # 数字以外の文字(英字・日本語など)と数字部分に分割
                match = re.match(r'([^\d]+)(\d+)', s)
                if match:
                    prefix, num = match.groups()
                    return (prefix, int(num))
                return (s, 0)

            for d in sorted(list(folder_updates.keys()), key=sort_key):
                msg += f"{d.strip()}: "
                for i,u in enumerate(folder_updates[d]):
                    if (i >= 4) and (u > 0):
                        msg += f"{lamps[i]}+{u},"
                msg += '\n'

        msg += '#oraja_helper\n'
        encoded_msg = urllib.parse.quote(msg)
        webbrowser.open(f"https://twitter.com/intent/tweet?text={encoded_msg}")

    def tweet_history(self):
        """月、年の統計情報をツイートする
        """
        logger.info(f"len(all_results):{len(self.all_results)}")
        stats_month = defaultdict(int)
        stats_year  = defaultdict(int)
        for i,r in enumerate(self.all_results):
            ts = datetime.datetime.fromtimestamp(r.date)
            key = f"{ts.year}/{ts.month:02d}"
            for i in range(4):
                stats_month[key] += r.judge[i]
                stats_year[str(ts.year)] += r.judge[i]
        total_notes = sum(list(stats_month.values()))

        msg = f"total notes: {total_notes:,}\n"
        last_year = "init"
        for month in reversed(list(stats_month.keys())):
            year = month[:4]
            if year != last_year:
                msg += f"\n({year}: {stats_year[year]:,})\n"
                last_year = year
            msg += f"{month}: {stats_month[month]:,}\n"
        msg += '#oraja_helper\n'
        encoded_msg = urllib.parse.quote(msg)
        webbrowser.open(f"https://twitter.com/intent/tweet?text={encoded_msg}")

class DataBaseAccessor:
    BMZ_LAMP_IDS = {
        'NoPlay': 0,
        'Failed': 1,
        'AssistEasy': 2,
        'LightAssistEasy': 3,
        'Easy': 4,
        'Normal': 5,
        'Hard': 6,
        'ExHard': 7,
        'FullCombo': 8,
        'Perfect': 9,
        'Max': 10,
    }

    def __init__(self):
        self.difftable = DiffTable() # 難易度情報を取得するために持っておく
        self.manage_results = ManageResults() # xml出力向けにOneResultの配列を持っておく
        self.db_updated_date = {} # 各dbfileの最終更新日時を覚えておく、必要なものだけ読み込む
        self.player_mode = 'beatoraja'
        self.bmz_last_history_id = None
        self.pending_bmz_results = []
        self.bmz_chart_cache = None
        self.df_scorelog = pd.DataFrame()
        self.df_score = pd.DataFrame()
        self.df_scoredatalog = pd.DataFrame()
        self.df_songdata = pd.DataFrame()
        self.df_songinfo = pd.DataFrame()

    def is_valid(self):
        """すべての設定ファイルが存在すればTrue,無効な設定があればFalseを返す

        Returns:
            bool: 判定結果
        """
        if self.player_mode == 'bmz':
            return os.path.exists(self.db_score) and os.path.exists(self.db_library)
        ret = True
        ret &= os.path.exists(self.db_score)
        ret &= os.path.exists(self.db_scoredatalog)
        ret &= os.path.exists(self.db_scorelog)
        ret &= os.path.exists(self.db_songdata)
        ret &= os.path.exists(self.db_songinfo)
        return ret

    def set_config(self, config:Config, reload_db: bool = True):
        """設定ファイルを読み込み、各dbfileのパスを更新する。

        Args:
            config (Config, optional): config情報。 Defaults to Config().
            reload_db (bool, optional): dbfileを即時リロードするか。 Defaults to True.
        """
        logger.info('config updated')
        self.config = config
        self.player_mode = getattr(config, 'player_mode', 'beatoraja')
        self.bmz_last_history_id = None
        self.pending_bmz_results = []
        self.bmz_chart_cache = None
        self.difftable.set_config(config)
        self.manage_results.set_config(config)
        if self.player_mode == 'bmz':
            profile_name = self._resolve_bmz_profile_name()
            profile_dir = os.path.join(self.config.oraja_path, 'data', 'profiles', profile_name)
            self.db_library = os.path.join(self.config.oraja_path, 'data', 'library.db')
            self.db_score = os.path.join(profile_dir, 'score.db')
            self.db_scorelog = ''
            self.db_scoredatalog = ''
            self.db_songdata = self.db_library
            self.db_songinfo = self.db_library
        else:
            self.db_songdata     = os.path.join(self.config.oraja_path, 'songdata.db')
            self.db_songinfo     = os.path.join(self.config.oraja_path, 'songinfo.db')
            self.db_score        = os.path.join(self.config.player_path, 'score.db')
            self.db_scorelog     = os.path.join(self.config.player_path, 'scorelog.db')
            self.db_scoredatalog = os.path.join(self.config.player_path, 'scoredatalog.db')

        # configが確定した時点でdbをリロード
        if reload_db:
            reload = self.reload_db()
            print(f"reloaded: {reload}")
        else:
            logger.info("db reload skipped")
        self.manage_results.set_config(config)

    def _resolve_bmz_profile_name(self):
        config_path = os.path.join(self.config.oraja_path, 'data', 'config.toml')
        try:
            with open(config_path, 'rb') as f:
                profile_name = tomllib.load(f).get('active_profile', 'default')
            return os.path.basename(str(profile_name)) or 'default'
        except (OSError, tomllib.TOMLDecodeError):
            logger.warning('BMZのactive_profileを取得できないためdefaultを使用します')
            return 'default'

    @staticmethod
    def _connect_readonly(dbpath):
        return sqlite3.connect(
            f'{Path(dbpath).resolve().as_uri()}?mode=ro',
            uri=True,
            timeout=5,
        )

    def load_one_dbfile(self, dbpath:str, dbname:str) -> pd.DataFrame:
        """1つのdbfileをロードする。最終更新時刻を用いて、更新のないものはスキップする。
        返り値は代入時に受け側でケアする必要がある。

        Args:
            dbpath (str): dbfileのパス
            dbname (str): dbfile内で対象とするtable名

        Returns:
            pd.DataFrame: 読み出した結果
        """
        current = os.path.getmtime(dbpath)
        last_updated_time = self.db_updated_date.get(dbname) or 0.0
        if current > last_updated_time:
            conn = sqlite3.connect(dbpath)
            self.db_updated_date[dbname] = current
            print(f"dbfile reloaded. (dbpath:{dbpath}, dbname:{dbname})")
            return pd.read_sql(f'SELECT * FROM {dbname}', conn)
        # else:
        #     print(f'dbfile is not updated! skipped.')

        """dbを一通りリロード
        """
    def reload_db(self) -> bool:
        """dbfileを一通りリロードする

        Returns:
            bool: score.dbに更新があった場合True
        """
        if not self.is_valid():
            print('dbfiles invalid! skipped')
            return False
        if self.player_mode == 'bmz':
            return self._reload_bmz_db()
        tmp_df_scorelog = self.load_one_dbfile(self.db_scorelog, 'scorelog')
        self.df_scorelog = tmp_df_scorelog if tmp_df_scorelog is not None else self.df_scorelog
        tmp_df_score = self.load_one_dbfile(self.db_score, 'score')
        self.df_score = tmp_df_score if tmp_df_score is not None else self.df_score
        tmp_df_scoredatalog = self.load_one_dbfile(self.db_scoredatalog, 'scoredatalog')
        self.df_scoredatalog = tmp_df_scoredatalog if tmp_df_scoredatalog is not None else self.df_scoredatalog

        tmp_df_songdata = self.load_one_dbfile(self.db_songdata, 'song')
        self.df_songdata = tmp_df_songdata if tmp_df_songdata is not None else self.df_songdata
        tmp_df_songinfo = self.load_one_dbfile(self.db_songinfo, 'information')
        self.df_songinfo = tmp_df_songinfo if tmp_df_songinfo is not None else self.df_songinfo

        #return (tmp_df_scorelog is not None) or (tmp_df_score is not None) or (tmp_df_scoredatalog is not None) or (tmp_df_songdata is not None) or (tmp_df_songinfo is not None)
        return (tmp_df_score is not None) and (tmp_df_scoredatalog is not None)

    def _reload_bmz_db(self):
        """score_historyの連番IDでBMZの新規リザルトを検出する。"""
        with self._connect_readonly(self.db_score) as conn:
            conn.row_factory = sqlite3.Row
            if self.bmz_last_history_id is None:
                row = conn.execute('SELECT COALESCE(MAX(id), 0) FROM score_history').fetchone()
                self.bmz_last_history_id = int(row[0])
                logger.info(f'BMZ履歴監視をid={self.bmz_last_history_id}から開始します')
                return False
            rows = conn.execute(
                'SELECT * FROM score_history WHERE id > ? ORDER BY id',
                (self.bmz_last_history_id,),
            ).fetchall()
        if not rows:
            return False

        parsed_results = []
        for row in rows:
            result = self._parse_bmz_history(row)
            if result is None:
                # library.dbへの反映待ちの可能性があるため、次の監視周期で再試行する。
                break
            parsed_results.append(result)
            self.bmz_last_history_id = int(row['id'])
        self.pending_bmz_results.extend(parsed_results)
        logger.info(f'BMZ新規履歴を{len(parsed_results)}件読み込みました')
        return bool(parsed_results)

    def _load_bmz_chart(self, sha256):
        if self.bmz_chart_cache is None:
            self.bmz_chart_cache = {}
            with self._connect_readonly(self.db_library) as conn:
                conn.row_factory = sqlite3.Row
                for chart in conn.execute(
                    'SELECT sha256, md5, title, length_ms FROM charts ORDER BY id'
                ):
                    if chart['sha256'] not in self.bmz_chart_cache:
                        self.bmz_chart_cache[chart['sha256']] = dict(chart)
        chart = self.bmz_chart_cache.get(sha256)
        if chart is None:
            # BMZ起動中のライブラリ再スキャンで追加された譜面も拾う。
            with self._connect_readonly(self.db_library) as conn:
                conn.row_factory = sqlite3.Row
                row = conn.execute(
                    '''SELECT sha256, md5, title, length_ms FROM charts
                       WHERE sha256 = ? ORDER BY id LIMIT 1''',
                    (sha256,),
                ).fetchone()
            if row is not None:
                chart = dict(row)
                self.bmz_chart_cache[sha256] = chart
        return chart

    def _parse_bmz_history(self, row):
        sha256 = row['chart_sha256']
        chart = self._load_bmz_chart(sha256)
        if chart is None:
            logger.warning(f'BMZ曲情報が見つかりません: {sha256}')
            return None

        judge = [
            int(row['fast_pgreat']) + int(row['slow_pgreat']),
            int(row['fast_great']) + int(row['slow_great']),
            int(row['fast_good']) + int(row['slow_good']),
            int(row['fast_bad']) + int(row['slow_bad']),
            int(row['fast_poor']) + int(row['slow_poor']),
            int(row['fast_empty_poor']) + int(row['slow_empty_poor']),
        ]
        notes = int(row['total_notes'])
        score = int(row['ex_score'])
        difficulties = sorted(set(
            self.difftable.search_from_hash(sha256)
            + self.difftable.search_from_hash(chart['md5'])
        ))
        option_parts = [row['arrange'] or 'Normal']
        if row['arrange_2p'] and row['arrange_2p'] != 'Normal':
            option_parts.append(f"2P:{row['arrange_2p']}")
        if row['applied_double_option'] and row['applied_double_option'] != 'Off':
            option_parts.append(row['applied_double_option'])
        result = OneResult(
            title=chart['title'],
            difficulties=difficulties,
            score=score,
            score_rate=f'{score / (notes * 2) * 100:.2f}' if notes else '0.00',
            lamp=self.BMZ_LAMP_IDS.get(row['clear_type'], 0),
            bp=int(row['bp']),
            judge=judge,
            sha256=sha256,
            date=int(row['played_at']),
            notes=notes,
            length=chart['length_ms'],
            option=' / '.join(option_parts),
        )
        result.pre_score = int(row['old_ex_score'] or 0)
        result.pre_bp = int(row['old_bp']) if row['old_bp'] is not None else 999999
        result.pre_lamp = self.BMZ_LAMP_IDS.get(row['old_clear_type'], 0)
        return result

    def parse(self, tmpdat) -> OneResult:
        """df_dataの1エントリを受けてOneResultに格納して返す。難易度の取得もここで行う。

        Args:
            tmpdat (DataFrame): 1プレイ分のデータ。判定はepg,lpgなどに入っている。

        Returns:
            OneResult: parseの結果
        """
        if type(tmpdat['sha256']) == str:
            hsh = tmpdat['sha256']
        else:
            hsh=tmpdat['sha256'].iloc[0]
        tmpsc = self.df_score[self.df_score['sha256'] == hsh].tail(1)
        tmp = self.df_scorelog[self.df_scorelog['sha256'] == hsh].tail(1)
        #pre_score = tmp.oldscore.iloc[0]
        notes = tmpsc.notes.iloc[0]
        # logger.debug(f'hsh:{hsh}\n')
        info = self.df_songdata[self.df_songdata['sha256'] == hsh].tail(1)
        # logger.debug(f'type(info):{type(info)}, info.shape:{info.shape}')
        if info.shape[0] > 0:
            title = info.title.iloc[0]
            length = info.length.iloc[0]
        else:
            return False
            title = info.title
            length = info.length
            logger.debug(f'shape[0]==0!!!, title={title}')
        lampid = tmpdat.clear#.iloc[0]
        judge = [
            tmpdat.epg+tmpdat.lpg,
            tmpdat.egr+tmpdat.lgr,
            tmpdat.egd+tmpdat.lgd,
            tmpdat.ebd+tmpdat.lbd,
            tmpdat.epr+tmpdat.lpr,
            tmpdat.ems+tmpdat.lms,
        ]
        score = judge[0]*2+judge[1]
        bp    = judge[3]+judge[4]+judge[5]
        bp   += (notes-judge[0]-judge[1]-judge[2]-judge[3]-judge[4]) # 完走していない場合は引く
        score_rate = f"{score/notes*100/2:.2f}"
        ret = OneResult(title=title, lamp=lampid, score=score, score_rate=score_rate, judge=judge, bp=bp, length=length, sha256=hsh, date=tmpdat.date, notes=notes)
        ret.difficulties = sorted(list(set(self.difftable.difftable[info.sha256.iloc[0]]+self.difftable.difftable[info.md5.iloc[0]])))
        if tmpdat['playcount'] > 1:
            ret.pre_score = tmp.oldscore.max()
            ret.pre_bp = tmp.oldminbp.min()
            ret.pre_lamp = tmp.oldclear.max()
        return ret
        #return title, lampid, score, pre_score, score_rate, tmpdat.date, judge

    def read_one_result(self):
        """最新のリザルト1つを受け取って処理する。manage_results及びplaylogに登録する。
        """
        if self.player_mode == 'bmz':
            results = self.pending_bmz_results
            self.pending_bmz_results = []
            for result in results:
                logger.info(f'BMZ result: title={result.title}, difficulties={result.difficulties}')
                result.disp()
                self.manage_results.add_result(result)
            return len(results)
        idx = len(self.df_scoredatalog) - 1
        tmp_song = self.df_scoredatalog.iloc[idx, :]
        tmp_result = self.parse(tmp_song)
        logger.info(f'read_one_result, idx={idx}, title={tmp_result.title}, difficulties={tmp_result.difficulties}')
        tmp_result.disp()
        self.manage_results.add_result(tmp_result)

    def read_old_results(self):
        """oraja_helper起動前のリザルトをself.manage_resultsに追加する。
        manage_results.all_resultsへの登録及び、オフセット条件を満たすもののmanage_results.today_resultsへの登録も行う。
        """
        self.manage_results.load() # orh(ログ)を読み出した状態にしておく
        logger.info(f'現在の曲数:{len(self.manage_results.all_results)}, この時刻以降のリザルトを読み込む: {datetime.datetime.fromtimestamp(int(datetime.datetime.now().timestamp()) - self.config.autoload_offset*3600)}')
        if self.is_valid():
            if self.player_mode == 'bmz':
                with self._connect_readonly(self.db_score) as conn:
                    conn.row_factory = sqlite3.Row
                    rows = conn.execute('SELECT * FROM score_history ORDER BY id').fetchall()
                logger.info(f'len(BMZ score_history): {len(rows)}')
                for row in rows:
                    tmp_result = self._parse_bmz_history(row)
                    if tmp_result:
                        self.manage_results.add_result(tmp_result)
                self.manage_results.update_stats()
                self.manage_results.all_results.sort()
                self.manage_results.save()
                return
            #log = self.df_scoredatalog[self.df_scoredatalog['date'] > cur_time.timestamp()]
            log = self.df_score
            logger.info(f'len(df_score): {len(log)}')
            for index,row in log.iterrows():
                tmp_result = self.parse(row)
                if tmp_result:
                    self.manage_results.add_result(tmp_result)
        # 全件ロード後に統計情報更新を行い、today_resultsの更新もする
        self.manage_results.update_stats()
        self.manage_results.all_results.sort()
        self.manage_results.save()

    def test_write_playlog(self):
        """テスト用。scoredatalogからparseして作ったDataFrameを書き出す
        """
        out = None
        out_list = []
        for i,d in self.df_scoredatalog.iterrows():
            try:
                parse_result = self.parse(d)
                if parse_result:
                    p = parse_result.to_dataframe()
                    out_list.append(parse_result)
            except Exception:
                logger.error(traceback.format_exc())
                continue
            if out is None:
                out = p
            else:
                out = pd.concat([out, p], ignore_index=True)
        
        # gz+json
        out.to_parquet('test.orh', compression='zstd')

        # bz2+pickle
        with bz2.BZ2File('test.bz2', 'wb', compresslevel=9) as f:
            pickle.dump(out_list, f)

        with open('test.pkl', 'wb') as f:
            pickle.dump(out_list, f)

if __name__ == '__main__':
    acc = DataBaseAccessor()
    config = Config()
    acc.set_config(config)
    table_names = [t['name'] for t in acc.difftable.tables]
    acc.config.autoload_offset = 12


    # acc.manage_results.tweet_summary()
    #acc.read_old_results()
    acc.manage_results.update_stats()
    acc.manage_results.save()
    acc.manage_results.write_history_xml()
    acc.manage_results.write_updates_xml()
