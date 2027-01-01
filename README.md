# agh-report

[AdGuard Home](https://github.com/AdguardTeam/AdGuardHome) が止めた数を1時間ごとに集計して、カレンダー付きの静的なページにします。AWStatsと同じ考え方です。

個人が作った非公式のツールです。AdGuardとは関係ありません。([English](README.en.md))

![月のページ。止めた数の合計、カレンダー、日ごとのグラフ](docs/screenshot.png)

(画面の数字は作り物です)

- **ページを開いても、集計は走りません。** 集計はtimerが動かした時だけです
- **読み終えたログは、二度と読みません。** 日ごとの集計を別に残すので、AdGuard Homeのログが消えたあとも記録は残ります
- **年 → 月(カレンダー) → 日 → 時間** とたどれます
- 必要なのはPython 3.6以降だけです。追加のライブラリ、データベース、外部との通信は要りません
- 元のログは読むだけです。AdGuard Homeの設定も変えません

## 入れる前に

- **インターネットに公開しないでください。** 家の中から見るためのものです。理由は「[インターネットに公開しないでください](#インターネットに公開しないでください)」にあります
- **ログイン機能はありません。必要な方は、各自で用意してください。** やり方は「[ログインを付けたい場合](#ログインを付けたい場合)」にあります
- 設定画面もありません。設定は、サーバーに入ってファイルを直します
- 端末の名前やIPアドレス、通した相手の名前は載りません。ただし**止めた相手の名前は載ります**。家族などに見せる前に、一度目を通してください。心配なら `unknown = hide` にすると、呼び名のある相手だけが並びます
- AdGuard Homeのクエリログが有効で、ファイルに保存する設定になっている必要があります
- 置き場所は、AdGuard Homeと同じサーバーです。Linuxとsystemdを前提にしています

## 入れ方

```sh
sudo sh install.sh
sudo vi /etc/agh-report/agh-report.conf

sudo systemctl start agh-report.service
sudo journalctl -u agh-report.service -n 20 --no-pager

sudo systemctl enable agh-report.timer agh-report-web.service
sudo systemctl restart agh-report.timer agh-report-web.service
```

最初の設定では、サーバー自身からしか見られません。ほかの端末から見るには、設定の `[web]` の `listen` をサーバーのLAN側のIPアドレスにして、使っているファイアウォールで `port` を開けてください。nginxやApacheを使うなら、「[Webサーバーを通して見る場合](#webサーバーを通して見る場合)」を見てください。

入れ替える時も `sudo sh install.sh` です。`/etc/agh-report` の設定と、これまでの記録には触りません。

## Webサーバーを通して見る場合

やり方は2つあり、**付属の配信(`agh-report-web.service`)の扱いが逆**です。

| やり方 | 付属の配信 | `listen` |
|---|---|---|
| A. Webサーバーが `/srv/agh-report` を直接配る | **止める** | 使わない |
| B. 同じサーバーのWebサーバーが中継する(リバースプロキシ) | **動かしたまま** | `127.0.0.1` のまま |

Aの場合は、付属の配信を止めます。

```sh
sudo systemctl disable --now agh-report-web.service
```

`install.sh` で入れ替えても、止めた配信が勝手に動き出すことはありません。ただし、最後に表示される手順には `agh-report-web.service` も含まれるので、そこは除いて実行してください。

Bの場合の、Apacheの例です(`mod_proxy` と `mod_proxy_http` が必要です)。

```apache
RedirectMatch ^/agh-report$ /agh-report/
<Location "/agh-report/">
    ProxyPass        http://127.0.0.1:8081/
    ProxyPassReverse http://127.0.0.1:8081/
</Location>
```

ページの中のリンクは同じフォルダーの中だけを指すので、`/agh-report/` は好きな場所に変えられます。RHEL系で503になる時は、SELinuxが中継を止めていることがあります。`sudo setsebool -P httpd_can_network_connect on` で許可できます。

## ログインを付けたい場合

このツールは、できたページを配るだけです。ログインが必要なら、上のAかBの形にして、Webサーバーの側で認証(Basic認証など)をかけてください。Bの例なら、`<Location>` の中に認証の設定を足します。

- **付属の配信に、ほかの端末から直接つながる状態を残さないでください。** Webサーバーに認証をかけても、`port` の方から**ログインなしで見えてしまいます**。Aなら配信を止め、Bなら `listen` を `127.0.0.1` にします
- `listen` をLAN側のIPアドレスに変えていた場合は、`127.0.0.1` に戻してから `sudo systemctl restart agh-report-web.service` を実行し、ファイアウォールで開けた `port` も閉じてください
- Basic認証のパスワードは、HTTPのままだと暗号化されずに流れます。HTTPSと組み合わせてください

## インターネットに公開しないでください

ページは単体で動くので、`/srv/agh-report` の中身をよそのWebサーバーに置いても表示できてしまいます。それでも、**公開はしないでください**。

- **留守が分かります。** 時間帯ごとの件数が載るので、家に人がいる時間や、旅行中であることが読み取れます。毎時自動で送ると、それがほぼ実況になります
- **使っているものが分かります。** 止めた相手の名前から、使っているアプリやゲーム、機器の見当がつきます
- 検索に載せないための印(`noindex`)は入れてありますが、これはお願いであって、鍵ではありません。アドレスを知っていれば誰でも開けます

自分が外から見たいだけなら、VPNなどで家につなぐか、認証をかけてください。人に見せたいなら、日にちを置いて、見せてよい分だけを手で写すのが無難です。

## ファイルの分担

| 場所 | 中身 |
|---|---|
| `/opt/agh-report/` | プログラム、標準の言葉と呼び名。入れ替えると上書きされます |
| `/etc/agh-report/agh-report.conf` | 設定 |
| `/etc/agh-report/lang/` `labels/` | 自分用の言葉と呼び名。同じ名前なら、こちらが使われます |
| `/var/lib/agh-report/` | 日ごとの集計。バックアップするならここです |
| `/srv/agh-report/` | できたページ |

設定・言葉・呼び名を変えると、次の集計で全ページが自動で作り直されます。

## 呼び名を足す

`/etc/agh-report/labels/my.json` を作り、設定の `files` の先頭に足します。

```json
{
  "うちのテレビ": ["example-tv.com"],
  "_hidden": ["名前を出したくない相手.example"]
}
```

```ini
[labels]
files = my.json, extra.json, companiesdb.json
```

- ドメインの末尾で照合します。`example.com` と書けば `a.example.com` にも効きます
- 左に書いたファイルが優先です。同じファイルの中では、長く一致した方が優先です
- 呼び名がまだない相手は、集計した時の出力に多い順で出ます
- 記録は元のドメイン名のままなので、後から変えても過去のページに反映されます

`companiesdb.json` を新しくするには `python3 tools/update-labels.py` を動かします(この時だけGitHubと通信します)。

## 言葉を変える

`lang/ja.json` を土台に、変えたい所だけを書いたファイルを `/etc/agh-report/lang/` に置きます。

```json
{
  "extends": "ja",
  "title": "わが家の広告ブロック日報",
  "say": {"plain": ["今日もおつかれさま"], "record": ["新記録!"]}
}
```

`say` を書くと、ひとことの欄が出ます。`record` は最高記録、`up` は前の日より2割以上多い日、`quiet` は4割以上少ない日、`plain` はそれ以外です。`goal` を足すと、通算の目標に届いた日だけ、そちらを言います。

## 通算の目標

```ini
[report]
goal = 65535
goal_reset = yes
```

`goal` を書くと、通算がそこに届くまでの棒と、届いた日が出ます。カレンダーのその日には★が付きます。`goal_reset = yes` なら、届くたびに0へ戻して2周目、3周目と数えます。戻るのは見た目だけで、記録は消えません。

## 数え方

- 1日は0:00から23:59までです。AdGuard Homeの画面は「直近24時間」などで数えるので、数字は一致しません
- AdGuard Homeのログで `IsFiltered` が真のものを、止めた数として数えます
- 止められた相手が何度も問い合わせ直すと、その回数だけ増えます。1つのアクセスでも、IPv4とIPv6で2件になることがあります
- AdGuard Homeは新しい分をしばらくメモリに溜めてからログに書きます。直近の分は、次の集計で入ります

## ライセンス

- プログラム: MIT([LICENSE](LICENSE))
- `labels/companiesdb.json`: CC BY-SA 4.0([NOTICE](NOTICE))
