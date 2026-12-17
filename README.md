# oraja_helperとは？
beatoraja・BMZ Playerのプレーログ及び、その日に叩いたノーツ数をOBSで表示するツールです。
ゲーム画面のキャプチャではなく、プレイヤーのdbファイルを監視してデータを取得しています。

リザルトからノーツ数を割り出しているので、選曲画面での空打ちがカウントされず、正確なノーツ数が出ます。  
(pg+gr+gd+bd+見逃しprのみ加算)

OBSにこういう感じのやつが出せます。  
<img width="558" alt="Image" src="https://github.com/user-attachments/assets/3b032369-8eb9-49a4-84f2-6735e1685803" />

OBSソースの自動制御を行うこともできます。  
選曲画面/プレイ画面/リザルト画面のキャプチャ画像を登録することで、どんなスキンを使っていてもシーン検出ができます。  
(~~それどころか、beatoraja以外の音ゲーでも動く気がします~~)  
詳しくは[wiki](https://github.com/dj-kata/oraja_helper/wiki/OBS%E9%80%A3%E6%90%BA%E6%A9%9F%E8%83%BD%E3%81%AE%E8%A8%AD%E5%AE%9A%E6%96%B9%E6%B3%95)を参照してください。

配信画面風ビュー(whole_layout.html)、成果まとめビュー(receipt.html)、OBS自動制御の動作例(動画)  
https://x.com/cold_planet_/status/1964573250895434226

# 設定方法
1. [releaseページ](https://github.com/dj-kata/oraja_helper/releases)から一番上のoraja_helper.zipをDLし、好きなフォルダに解凍する
2. oraja_helper.exeを実行する
3. メニューバーのsettingsで使用するプレイヤーを選ぶ。beatorajaは本体とプレーヤーフォルダを指定する。BMZ Playerは下記の手順を参照
4. 必要に応じて、過去ログを取得する。(beatorajaでは月のノーツ数計算などに利用可能だが、連奏した曲などは取得不可。BMZ Playerでは`score_history`の全履歴を取得可能)
5. 必要に応じて、ツイート設定を変更する。
6. 必要に応じて、難易度表選択の欄で表示したくない難易度表のチェックを外す。
7. OBSに情報表示用HTMLをドラッグ&ドロップで挿入する。(ソース→追加→ブラウザからでも出来ます)  - 配信画面を想定したレイアウトを使いたい場合はwhole_layout.htmlを利用(幅1920，高さ1080)
  - プレーログ表示を追加する場合はtoday_result.htmlを利用(幅2000,高さ1500)
  - 統計情報ビューを追加する場合はinfo_detailed.htmlまたはinfo_grid.htmlを利用
  - その日の成果まとめビューを追加する場合はreceipt.htmlを利用(幅2400，高さ3000)
7. シーン(選曲、プレー、リザルト)ごとにOBSソースやシーンを自動制御したい場合は[wiki](https://github.com/dj-kata/oraja_helper/wiki/OBS%E9%80%A3%E6%90%BA%E6%A9%9F%E8%83%BD%E3%81%AE%E8%A8%AD%E5%AE%9A%E6%96%B9%E6%B3%95)を参考に設定する。一度上記設定を行っていれば、それ以降はoraja_helper.exeを実行するだけでOKですメイン画面に```db state: OK```と出ていれば動いています。  
8. rianIR用Endless Dream版をお使いの場合、以下のビューも利用可能です
  - now_playing.html: 難易度+曲名を表示(幅1000，高さ40)
  - history_cursong.html: その曲のプレーログを表示
  - random_pattern.html: ランダムの配置を表示(幅440，高さ100)

<img width="546" alt="Image" src="https://github.com/user-attachments/assets/4d13ade7-aa34-4e66-8e12-5d0e7bf0aa76" />

beatorajaのパス設定は以下のようになっていればOKです。
playerフォルダはdbファイルが入っているフォルダを指定してください。  
<img width="591" alt="Image" src="https://github.com/user-attachments/assets/405c5d73-de60-41e7-81be-790acf61df70" />

BMZ Playerは一度起動してから、settingsの「監視設定」で配布形態に合う方を選んでください。

- **BMZ Player（インストーラ版）**：選ぶだけでデータフォルダを自動検出します。設定を閉じ、メイン画面の `db state` が `OK` または `OK+PIPE` になれば準備完了です。
- **BMZ Player（portable版）**：従来どおり `bmz-player.exe` がある本体フォルダを指定します。旧設定の「BMZ Player」はこちらとして引き継ぎます。

インストーラ版では、インストール先（標準は `%LOCALAPPDATA%\Programs\BMZ Player`）直下に `data` があればそこを、なければ `%APPDATA%\BMZ Player` を参照します。oraja_helperからも見える環境変数 `BMZ_DATA_DIR` に絶対パスが設定されている場合は、その場所を優先します。自動検出時は起動ごとに保存先を確認するため、BMZ側でデータが移行されても設定し直す必要はありません。

見つからない場合や別の保存先を使う場合は「変更」で `library.db` があるフォルダを指定してください。「自動検出」で手動指定を解除できます。どちらの版でも `config.toml` の `active_profile` に対応する `profiles\<プロファイル名>\score.db` と、同じデータフォルダの `library.db` から履歴・曲情報・難易度表を読み込みます。

beatoraja・BMZ Playerのどちらでも、メイン画面にWalkure Offline互換の発狂BMSリコメンド値を `★18.10` の形式で表示します。数値の右にある「リコメンド」「逆リコメンド」から各一覧をブラウザで開けます。一覧の楽曲名・コース名からは対応するrianIRランキングへ移動できます。計算はバックグラウンドで行われ、DBと難易度表に変更がない場合は前回結果を再利用します。NEW GENERATION 発狂難易度表に収録された `GENOCIDE 2018` 段位コースのクリア状況も計算に反映します。BMZ Playerではアクティブプロファイルのスコアを読み込みます。

日次ツイートには、計算済みのリコメンド値を uptime の次の行に含めます。ツイート設定の「発狂BMSリコメンド値を含む」で切り替えられます（初期設定は有効）。

自動ツイート設定により、oraja_helper終了時にブラウザ上で以下のようなツイート画面が出ます。  
こちらの機能は```メニューバー内のTweet->daily```からも利用できます。  
※playtime(プレイ画面のみの合計時間)はOBS制御設定からプレイ画面の判定条件を登録した場合のみ表示されます。
<img width="588" alt="Image" src="https://github.com/user-attachments/assets/6d1de99d-d022-4f6f-97ec-eda0c6c0d56b" />

各ビューで表示対象とする難易度表を指定することもできます。
<img width="432" alt="Image" src="https://github.com/user-attachments/assets/2a726cfc-793f-4385-9264-4615c63bef39" />

# 各HTMLファイルについて
仕様上、OBSのブラウザソース以外では表示できないので注意。
各ファイルのサンプルを以下に示す。推奨サイズを記載するが、配信画面のレイアウトに合わせて変えるとよいです。

各HTMLファイルではカスタムCSS経由でカスタマイズすることができます。  
対応するソースをダブルクリックしてプロパティを開き、カスタムCSSの欄に記載してください。  
(1行目の```body{ background-color: rgba(0, 0, 0, 0); margin: 0px auto; overflow: hidden; }```は自動で挿入されています。)
<img width="1060" height="916" alt="image" src="https://github.com/user-attachments/assets/7534d532-dc6a-4867-b631-7ccf9b044a48" />

## today_result.html (プレーログ)
幅2000，高さ1500  
<img width="557" alt="Image" src="https://github.com/user-attachments/assets/a917bad9-dfe5-4f7c-b410-3fa817184ab9" />

以下のプロパティを設定することで、表示する曲数を変更できます。  
ランプ、スコア、BPが一切更新されなかったプレイを非表示にするための設定も可能です。  
ヘッダ部分(青い部分)の非表示設定も可能です。

```css
:root{
    /*   最大表示曲数を20曲に制限   */
    --num: 20;

    /*   更新のないログを表示しない   */
    --skip-no-update: 1;

    /* 1なら日付、ノーツ数などのヘッダ部を表示、0なら表示しない */
    --enable-header: 1;
}
```

## receipt.html (成果まとめ)
幅2400，高さ3000  
<img width="613" alt="Image" src="https://github.com/user-attachments/assets/6b122384-c17b-4aeb-86b4-d93493ddc6fd" />

以下のプロパティを設定することで、ヘッダ部分(青い部分)の非表示設定が可能です。
```css
:root{
    /* 1なら日付、ノーツ数などのヘッダ部を表示、0なら表示しない */
    --enable-header: 1;
}
```

## whole_layout.html (配信画面風レイアウト)
幅1920，高さ1080  
<img width="1590" alt="Image" src="https://github.com/user-attachments/assets/01e3111f-3d40-4ae5-a5a7-1b0ae185768a" />

注意:OBS制御設定からプレー画面の登録をしないとplaytime及びpaceが0のままになります。
(0のときはgridを消すように変更する予定)

以下のプロパティを設定することで、右上の時計が指定時刻に光る機能を利用できます。  
```css
:root{
  --enable-flash:1; /* 1なら指定時刻に光る機能を有効にする、0なら無効 */

  /* デフォルトでは23時56分に光るように設定されている。変更したい場合は変更する */
  --flash-hh: 23;
  --flash-mm: 56;
}
```

## now_playing.html (プレー中曲表示)
幅1000，高さ40  

**注意: rianIR用Endless Dream版でのみ動作します**
幅は配信画面のレイアウトに合わせて調整してください。プレー画面のときだけ、現在プレイ中の曲を `難易度 曲名` 形式で表示します。  
背景は透明で、文字列が表示幅に収まらない場合は自動で横スクロールします。

以下のプロパティを設定することで、文字サイズ、縁取り、スクロール速度、難易度の色を変更できます。
```css
:root{
  --font-size: 34px;
  --stroke-width: 3px;
  --scroll-speed: 60;
  --difficulty-color: #ffd84d;
}
```

## history_cursong.html (単曲プレーログ表示)
幅1920，高さ1000  
レイアウトに応じて自由に変更してください。

**注意: rianIR用Endless Dream版でのみ動作します**

## random_pattern.html (ランダム配置表示)
幅440，高さ100  

**注意: rianIR用Endless Dream版でのみ動作します**

## info_grid.html (情報ビュー、サイバー調)
幅1920，高さ200(横6列時)  
<img width="1308" alt="Image" src="https://github.com/user-attachments/assets/0a6be005-80be-4000-bc6a-ad0e98750c23" />

## info_detailed.html (情報ビュー、シンプルな見た目)
幅1920，高さ160  
<img width="1356" alt="Image" src="https://github.com/user-attachments/assets/2add8d33-1227-4192-8e22-08f4e97e0aeb" />

以下のプロパティを設定することで、1行に表示するパネルの数を変更できます。  
```css
:root{
  /* デフォルトでは1行に6列分表示 */
  --grid-columns: 6;
}
```

# その他
今後追加するかもしれない機能
- リザルト画像の自動保存

## BMZ Player の named pipe 連携

対応版の BMZ Player は、選曲譜面・プレイ開始時の配置・終了判定・リザルトを named pipe で送信します。設定で BMZ Player を選ぶと受信が有効になります。now_playing.html、history_cursong.html、random_pattern.html でも利用できます。実行ファイル版では、この変更を含めて再ビルドしてください。

従来の DB 監視を併用し、同じ結果は既存の重複判定でまとめます。クイックリトライの終了イベントはメトリクスだけを統計に反映し、pipe 経由の正式リザルトには追加しません。BMZ の DB に保存済みの結果は従来どおり読み込みます。source が bmz-player のイベントだけを BMZ モードで受け付け、beatoraja のイベントと履歴を混ぜません。

開発時の受信回帰テスト: .codex-venv/bin/python -B -m unittest test_pipe_events.py
