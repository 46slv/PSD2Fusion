# Clean graph: Fusion 実コンポでの配置・フォルダ・非表示レイヤー調査（2026-12-31）

対象ソース: `fabb352b917532425b677942318783dee4ff1a5d`。Resolve Studio 21.2.1.7 の実際に開かれていたコンポを読み取り専用 SDK と Cua Driver の対象ウィンドウキャプチャで調査した。変換元・コンポ・保存状態・GUI・再生位置は変更していない。本書は観測と修正仕様であり、修正実装や新しい画素検証の完了報告ではない。制作素材・画像・個人パス・プロジェクト識別子は掲載しない。

## 1. 実際の配置

- manifest: `0.5.1-practical-bbox`、`graph_style=clean`、`practical_style=mask`。40葉、15 PSDフォルダ、40 asset entries。graph tool_count=107。
- SDK top-level ToolList: 135 entries = Background16 + Loader40 + MultiMerge19 + Merge21 + Custom7 + MediaOut1 + Underlay3 + LUTBezier28。LUTBezier28はCustomの内部補助（`TOOLB_Visible=false`）であり、非表示PSDレイヤーではない。画面に配置された107点、うち処理ノード104。
- 主幹は透明背景→最上位の4つのMultiMerge→MediaOutでほぼ同じY。処理104点の中心座標に同一点の重複0。ただし実データ接続113辺（内部modifier除外）を直線化して、両端を共有しない厳密交差を数えると46組。これはホストの実配線曲線とは別の幾何学的指標。
- Cua Driverの実画面でも、MediaOutの絵は表示されていたが、下部Flowに長い斜め配線・多くの交差があり、青いUnderlayの上辺が枝の途中に入り、いくつもの処理ノードが青枠外に出て見える。第三の枠は画面外で全体目視できなかった。中心の重複なし、主幹ほぼ水平、という指標だけでは読みやすさを合格にできない。

**実装調査:** [arrange_layout.py](../psd2fusion/arrange_layout.py) L299–337 は初期座標がUnderlayの矩形内かで所属を決め、セグメント単位で横方向へ移動する。L351–386 は処理データ不変・主幹左→右・同一点なし・数値上の矩形非重複を検査する。実際の線の交差数や、ホストの見た目で枠が所属ノード全体を覆うことはこの判定と同じではない。Underlay座標原点やサイズ単位の解釈差、再読み込みによる差、初期矩形依存の所属誤判定、セグメント移動による経路の交差はそれぞれ独立原因候補で、まだどれが今回の断定原因かは未検証。

## 2. 「謎のグループ」の正体

実コンポの3つは `TOOLS_RegID=Underlay`、`Comments="PSD folder: ..."`、接続なし。実PSD最上位の非空フォルダを示す青い注釈。GroupOperator/MacroOperatorは0件。内側のフォルダもMultiMerge/透過Canvas・クリップ境界で合成されているので、青枠は画像の処理や論理的なグループを構成していない。削除しても配線と処理自体を変えない限り画素を変える理由はないが、現在のコンポで削除は試していない。

[clean_graph.py](../psd2fusion/clean_graph.py) L86,103,147,151–167 の現行仕様は最上位の非空PSDフォルダにのみUnderlayを生成する。下の階層までGroupOperatorとして保持する現行コードではない。過去の希望は「元PSDフォルダに準拠したグループ、各Group Mergeを水平に、レイヤー処理枝を垂直に、クリップ/マスクは対象に寄せる。無関係な新規グループは作らない」。そこから判断すると、Underlayは整理用に限り、不要ならなしでよい。元フォルダ階層を見失わせないことが必要。なおPSD Pass Throughフォルダは親backdropを使うので、見た目の整理のために単純な透明背景内GroupOperatorへ隔離すると混色が変わり得る（L90–107）。論理階層と合成域は別仕様として検証する。

**追加要件:** 真のグループは展開した状態でも内部のノード名・主幹・枝・接続が読みやすく整理されること。折りたたんだ時にすっきり見えるだけでは合格にしない。元PSDの意味のあるフォルダ境界や編集の単位として展開可能なGroupOperatorを使うこと自体は妨げない。GroupOperatorをゼロにすることは目標ではない。配線を隠す目的だけの疑似グループや過剰なUnderlayを増やさず、既存グループの内部を展開・開いた状態で個別に受入する。

## 3. 非表示PSDレイヤーの保持と復帰

実参照manifestの `hidden_detached=[]`、ソースの `visible=false` は最上位フォルダ1件、`effective_visible=false` は祖先のため計7項目（そのフォルダ自身を含む）。40素材entriesに対し実40 Loaderで、葉はノードとして保持されている。個々のasset SHA全件再照合や画素復帰試験までは行っていない。

実SDK: 対象の最終スタック `MM01_4.LayerEnabled1=0`、接続は保持。フォルダの内部スタックの接続済みレイヤーは有効のまま。さらにその入力元 `ClipMatte48_...` (Merge In) で `TOOLB_PassThrough=true`。これが重要な二重無効化で、外側MultiMergeの一項目だけを再ONにしても、内側のクリップ結果が復帰しない可能性がある。現場では片方だけ切り替えるので、設計上の不具合として扱う。原画上の実再表示結果は未操作・未確認。

コード根拠:

- [clean_graph.py](../psd2fusion/clean_graph.py) L56–78: `_visible_here` が局所visibleを残し、非表示祖先の子は元の局所オン・オフを維持。通常レイヤー/隔離フォルダは `LayerEnabledN` を切替点とする。Loaderは切断しない。
- L90–103: Pass Throughフォルダは親backdropを維持するCustom+Merge境界、非表示はそのMergeのPassThroughを使う。
- L127–146: 非表示クリップmemberは合成MergeでPassThroughになる（L140）。一方で非表示**base**に対してもClipMatte自体をPassThrough（L144）、さらに同じbaseをouter MultiMerge entryとして追加（L146→L73でdisabled）。これが実機で観測した二重スイッチ。古い[テスト](../tests/test_clean_graph.py) L128–135 は実際に両方disabledを期待しており、合格しても一操作の復帰は保証されない。
- PSDのフォルダblend「Pass Through」とFusionツールのバイパス `PassThrough=true` は意味が異なる。

**期待仕様:** 元PSDの非表示葉/フォルダは素材・順序・マスク・クリッピング・局所enabledをそのまま保持。非表示を表す実効的な操作点はその所有境界に原則一つ。通常/クリップbaseの親MultiMergeはLayerEnabled、クリップmemberは所属ClipMergeのPassThrough、backdrop依存Pass Throughフォルダは専用FolderMergeのPassThrough。非表示クリップbaseの内部ClipMatteは本来のクリッピング処理を保ち、外側LayerEnabledが0の間だけ全体を除外する方式を第一候補とする。再表示でクリップmemberの色、共有base α、子の局所非表示まで一度で復帰すること。テストの二重disable期待はこの仕様へ置き換える。ホストで成立しない場合は理由と明示的な復帰手段を返し、見かけだけの有効化を合格にしない。

## 4. 最小修正と再現・受入

1. **配置の受入**: 独立した合成fixtureで、最上位2フォルダ＋入れ子2階層、複数のMerge・MultiMerge、短いclip/mask、非表示枝を含める。SDKの `GetToolList(False)`、`CurrentFrame.FlowView.GetPosTable(tool)`、各Inputの `GetConnectedOutput()` から座標・辺を収集。内部modifierを除外した中心線交差、経路長、実ノードの重なり、主幹の単調性、枠内所属を比較。主幹の左→右、各スタックの入力枝が上から素直に接続、共有maskのみ必要な交差を許容。元のPSD階層ID/パスから所属を確定し、矩形だけに頼らない。枠は最終座標で再計算し、Fit Allと100%局所画面で名前・枝・枠を読めること。真のGroupOperatorがある場合は、各グループの展開/内部を表示した状態で同じレイアウト検査を行う（折りたたみ状態のみの受入は不可）。同じ座標原点/サイズ解釈を実Hostでも確認。不要な注釈の生成なし。
2. **非表示の受入**: 可視/非表示葉、局所ONの葉を持つ非表示フォルダ、同一フォルダの局所OFF葉、非表示クリップbase、非表示member、Pass Throughフォルダと部分透明backdropを別fixture化。初期OFFのRGBAが非表示要素なしの対照と一致。該当の一つのスイッチだけをON→可視状態から生成した対照と一致→OFFで初期RGBAに戻す。保存再読込後も成立。α・順序・クリップ・マスクを比較する。処理の移行は別候補で行う。
3. **既存の不変性ゲート**: 配置修正はViewInfoと必要な非処理注釈だけ可変、非位置正規化SHAまたは意味グラフが一致、同一フレーム出力も一致。visibility修正は対象ゲートだけ変化し、表示中の他要素のパラメータ・演算を保持。新規変換に統合する前に独立コンポで実見た目/数値検証。
4. **残件**: 実コンポでのON/OFF・画素比較、最適配置・Underlay原点の実機校正は未確認。既存ResolveNodeKitの実装担当と単一Writerで調整する。本調査ではそのrepoを変更せず、実制作コンポも未変更。修正は独立候補を作ってから適用する。


## 5. 追加の設計方針（2026-12-31 更新）
- GroupOperator をゼロにすることやノード数の削減は完了条件ではない。PSD のフォルダ階層を実際の編集可能な意味単位として保持する。必要な入れ子の GroupOperator は使用してよい。
- Group を展開した状態で、内部の合成主幹、素材枝、クリッピングとマスクの位置、入出力が追える配置とする。折りたたみ時だけでは不合格。素材固有例外や不要なグループを増やさない。
- 現実装の Underlay は見た目の注釈であり、GroupOperator の代替として編集性を満たしたとは扱わない。
- 候補は現在の合成、クリッピング、色、非表示単一スイッチを維持したまま、独立した fixture で実 Group の入出力・展開・保存再読込を確認してから本素材で比較する。現行出力を悪化させない。
- 0.5.2 の実機では既存未接続 MediaOut Index 0 を再利用し、接続済み comp には挿入しないこと、ClipMatte を常時活動させることで親の単一スイッチ OFF→ON→OFF が復帰することを確認。0.5.3 は UnderlayInfo の X=中央・Y=上端という実機座標系を正し、表示枠内の所属ノードと 5K RGB の完全一致を確認した。これは native GroupOperator 化の合格を意味しない。

## Expanded-frame geometry (v0.5.6)

The previous center-point-only check missed native GroupOperator windows.
Arrangement now proceeds bottom-up and reserves the actual serialized
`GroupInfo.Size` width, height and anchor offsets in the parent scope. Node
rectangles include connectors. Each semantic column is stretched horizontally
as necessary, then stacked upwards/downwards from the unchanged common Merge
rail; distant/large background groups do not lengthen unrelated branches.
Parent views enclose the **full child rectangles** with margins, recursively.
Collapsed windows use the same coordinates so ordinary edits remain possible;
expand the desired group and pan/zoom the Fusion flow as needed. Simultaneously
expanded very large nested groups use more canvas space by design.

This is a view-only change; compiler, blend modes, group/clip membership and
source assets are unchanged. Re-import a PSD to generate the expanded-frame
layout. For an older narrow group in Arrange Nodes, native Fusion does not
permit live frame resize through the tested position API; use the explicit
layout-only arranged `.comp` copy (the active original remains unchanged).

### Native MediaOut row snapping (SHIRO-WS)

The Windows host can snap a reused unconnected Index 0 MediaOut independently
of the fractional pasted Merge rail. A synthetic four-group nested fixture
measured `FlowView.GetPos` y expected 0.585, actual 1.009 (0.424 grid units).
The previous 0.02-row check rejected a correct connection and rolled back.
Accept at most 0.55 rows of readback difference (half native grid plus rounding
allowance); retain the connection, identity, and rollback guards. This changes
only the launcher guard, not the PSD compiler, graph layout or rendering.
The same fixture then imported as 49 tools/4 groups/5 scopes with no overlaps;
the installed Arrange Nodes repaired a deliberately introduced overlap (11
moves, processing digest identical), and the 96x96 render completed.
