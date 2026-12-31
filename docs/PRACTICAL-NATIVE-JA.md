# PSD2Fusion Practical Native v0.2.1（Windows / Resolve Fusion）

## 使い方

1. 展開したフォルダで `Setup-PSD2Fusion.cmd` を一度実行（無料Python依存を専用venvに導入）。既存Python 3.12/3.13を利用。
2. `Launch-PSD2Fusion.cmd` をダブルクリック。PSDまたはフォルダと出力先を選び、変換。CLIでも `venv\Scripts\python -m psd2fusion.practical "PSDファイルまたはフォルダ" -o "出力先"`。
3. 出力先の各 `<PSD名>-<SHA先頭10字>/PSD2Fusion.comp` を、ResolveのFusion Compositionへ読み込む。`assets/` は一緒に保持。Fusionのタイムライン/コンポサイズはPSD原寸に合わせる。出力は画像ノード、Merge、GroupOperator、BitmapMask、ChannelBoolean等で編集可能。
4. 移動した場合は `venv\Scripts\python -m psd2fusion.relink "変換フォルダ"` で素材SHAを確認し、新しい `PSD2Fusion-relinked.comp` を生成。変換済み同一内容は再実行しても再利用。異なる状態や中断出力は上書きしない。

## クリッピング

- `ClipBaseMatte…` はPSDのベースのαを持つ共有マット。連続クリップを一つの局所RGBスタックで評価し、`ApplyClipBaseMatte…` でベースのαを一度だけ戻す。各クリップで基底αを二重に乗せないので半透明が膨らまない。マットを編集すればクリップ群に反映される。
- 非Normalクリップの `ClipMemberMask…` は標準 **BitmapMask / Channel=Alpha**。標準Mergeの青い EffectMask と ApplyMode / Blend に接続。Normalはメンバー固有αで通常Merge。clipped Linear Dodgeの特殊late-clampありは旧検証済みルートへ（明示）。
- 普通のピクセルマスクは別 `assets/mask-*.png` のLoader→標準Merge Operator=In。隠れた原PSDピクセルもassetsに残す。空レイヤーは透明。元PSDを変更しない。
- 正しいFuID（`Soft Light`, `Hard Light` 等は空白入り）を使用。Set/Getだけでなく実レンダーで確認済み。
- 画像は元キャンバス寸法の独立レイヤーPNG。オーバースキャン外はクリップ、項目位置は画素に保持、各Merge/Loaderを編集可能。GroupOperator内部は独立ローカル座標、元名はCommentsに保存する。非表示leafは切り離して保持、非表示groupの素材・階層はmanifestに保持（表示復帰自動化までは未対応）。

## 範囲

実素材で Normal, Multiply, Overlay, Linear Dodge, Lighten, Darken, Linear Burn, Soft Light, Hard Lightを確認。Screenは旧パリティ実績と今回ID登録の確認（今回の実素材では未出現）。明示的clbl=false・vector mask・advanced density/feather/real mask・非既定fill opacity・style effect・未知blend・ICC付き文書/非8-bit RGBは黙って誤変換せず停止。Smart Object/文字のstored raster cacheは利用可能なら選択的ラスタ化（native text/shape編集は非対応）。同機能の実素材確認なし。Pass Throughは既存標準構造の不透明度1のみ、今回実素材ではなし。埋込合成プレビューは現レイヤー状態と異なることがあるため、勝手なレイヤー非表示で合わせない。5000px級は16GB GPUで1frame約69sの重いケースがあり再生速度は保証しない。

実PSD/EXR/DRPは本人のCDs Noteの独立作業領域に保持。公開repo/main/既存プラグイン/Adobe元PSDへの変更なし。旧 `python -m psd2fusion` と旧Compose Scriptは保全、新CLIは `psd2fusion.practical`。個人環境の標準プラグイン/Comp Scriptメニューへの自動インストールは行わない。
