import { toaster } from "@/components/ui/toaster";
import { useCallback, useRef, useState } from "react";
import { deleteSpreadsheetData, getSpreadsheetData, importSpreadsheet } from "../api/spreadsheet";
import { parseCsv } from "../parseCsv";
import type { InputType, SpreadsheetComment } from "../types";
import { getBestCommentColumn, getCsvColumnCandidates } from "../utils/columnScorer";
import { showErrorToast } from "../utils/error-handler";

/**
 * 入力データを管理するカスタムフック
 */
export function useInputData(onDataLoaded: (commentCount: number) => void) {
  // 入力タイプの状態
  const [inputType, setInputType] = useState<InputType>("file");
  // 非同期の処理（CSV の解析など）が終わった時点の入力タイプを、再描画を待たずに参照するための控え
  const inputTypeRef = useRef<InputType>("file");
  const getInputType = useCallback(() => inputTypeRef.current, []);

  // CSVファイル関連の状態
  const [csv, setCsv] = useState<File | null>(null);

  // スプレッドシート関連の状態
  const [spreadsheetUrl, setSpreadsheetUrl] = useState<string>("");
  const [spreadsheetImported, setSpreadsheetImported] = useState<boolean>(false);
  const [spreadsheetLoading, setSpreadsheetLoading] = useState<boolean>(false);
  const [spreadsheetData, setSpreadsheetData] = useState<SpreadsheetComment[]>([]);
  const [importedId, setImportedId] = useState<string>("");

  // カラム関連の状態
  const [csvColumns, setCsvColumns] = useState<string[]>([]);
  const [selectedCommentColumn, setSelectedCommentColumn] = useState<string>("");
  const [selectedAttributeColumns, setSelectedAttributeColumns] = useState<string[]>([]);
  // CSV タブに戻ったときの再解析が終わっていないか（終わるまで作成を受け付けない）
  const [csvParsing, setCsvParsing] = useState<boolean>(false);

  /**
   * 最適なカラムを選択する関数
   */
  const selectBestColumn = useCallback(
    (data: Record<string, unknown>[]) => {
      if (data.length === 0) return;
      const columns = Object.keys(data[0]);
      setCsvColumns(columns);

      // スコアに基づいて最適なカラムを選択
      const bestColumn = getBestCommentColumn(data);
      if (bestColumn) {
        setSelectedCommentColumn(bestColumn);
      }

      onDataLoaded(data.length);
    },
    [onDataLoaded],
  );

  // CSV タブに戻ったときの再解析の世代。CSV の差し替え・削除やタブ切替のたびに進め、古い解析結果を捨てる
  const csvReloadVersion = useRef(0);

  /**
   * CSVファイルの設定。
   * 解析と列候補の決定は CsvFileTab が世代管理つきで 1 回だけ行うので、ここでは state を入れるだけにする。
   */
  const handleCsvChange = useCallback((file: File | null) => {
    ++csvReloadVersion.current;
    setCsvParsing(false);
    setCsv(file);
  }, []);

  /**
   * スプレッドシートのインポート
   */
  const handleImportSpreadsheet = useCallback(
    async (id: string) => {
      if (!spreadsheetUrl.trim()) {
        toaster.create({
          type: "error",
          title: "入力エラー",
          description: "スプレッドシートのURLを入力してください",
        });
        return;
      }

      setSpreadsheetLoading(true);
      try {
        await importSpreadsheet(spreadsheetUrl, id);
        setImportedId(id);

        // スプレッドシートのデータを取得
        const commentData = await getSpreadsheetData(id);
        setSpreadsheetData(commentData.comments);

        // 取り込み中に別の入力（Polis など）へ切り替えていたら、列とクラスタ数をそちらの値のまま残す。
        // スプレッドシートのタブに戻った時に handleInputTypeChange が spreadsheetData から作り直す
        if (commentData.comments.length > 0 && inputTypeRef.current === "spreadsheet") {
          selectBestColumn(commentData.comments as unknown as Record<string, unknown>[]);
        }

        toaster.create({
          type: "success",
          title: "成功",
          description: `スプレッドシートのデータ ${commentData.comments.length} 件を取得しました`,
        });
        setSpreadsheetImported(true);
      } catch (error) {
        showErrorToast(toaster, error, "データ取得エラー");
        setSpreadsheetImported(false);
      } finally {
        setSpreadsheetLoading(false);
      }
    },
    [spreadsheetUrl, selectBestColumn],
  );

  /**
   * スプレッドシートデータのクリア
   */
  const handleClearSpreadsheetData = useCallback(async () => {
    try {
      setSpreadsheetLoading(true);
      if (importedId) {
        await deleteSpreadsheetData(importedId);
      }

      toaster.create({
        type: "success",
        title: "成功",
        description: "データをクリアしました",
      });
    } catch (error) {
      showErrorToast(toaster, error, "警告");
    } finally {
      // UIの状態をリセット
      setSpreadsheetImported(false);
      setSpreadsheetData([]);
      setSpreadsheetLoading(false);
      setImportedId("");
      setSpreadsheetUrl("");
      setSelectedCommentColumn("");
      setSelectedAttributeColumns([]);
      setCsvColumns([]);
    }
  }, [importedId]);

  /**
   * 入力タイプ変更時のハンドラー
   */
  const handleInputTypeChange = useCallback(
    (newType: InputType) => {
      setInputType(newType);
      inputTypeRef.current = newType;
      const version = ++csvReloadVersion.current;
      setCsvParsing(false);
      // 属性列の選択は入力ごとのものなので、移動元のタブの選択を引き継がない
      setSelectedAttributeColumns([]);

      if (newType === "file" && csv) {
        // 解析が終わるまで、移動元のタブの列・コメント列の選択を残さない
        setCsvColumns([]);
        setSelectedCommentColumn("");
        setCsvParsing(true);
        // CSVのカラムを再構築（CsvFileTab と同じく合成 id 列は候補に入れない）
        parseCsv(csv)
          .then((parsed) => {
            if (version !== csvReloadVersion.current) return;
            setCsvParsing(false);
            if (parsed.length === 0) return;
            const rows = parsed as unknown as Record<string, unknown>[];
            setCsvColumns(getCsvColumnCandidates(rows));
            setSelectedCommentColumn(getBestCommentColumn(rows) || "");
            onDataLoaded(rows.length);
          })
          .catch((error) => {
            if (version !== csvReloadVersion.current) return;
            setCsvParsing(false);
            showErrorToast(toaster, error, "CSVファイルの読み込みに失敗しました");
          });
      } else if (newType === "spreadsheet" && spreadsheetData.length > 0) {
        // スプレッドシートのカラムを再構築
        selectBestColumn(spreadsheetData as unknown as Record<string, unknown>[]);
      } else {
        // データがない場合はカラムリセット
        setCsvColumns([]);
        setSelectedCommentColumn("");
      }
    },
    [csv, spreadsheetData, selectBestColumn, onDataLoaded],
  );

  /**
   * スプレッドシートのインポートが可能かどうか
   */
  const canImport = spreadsheetUrl.trim() !== "" && !spreadsheetImported;

  return {
    inputType,
    csv,
    csvParsing,
    spreadsheetUrl,
    spreadsheetImported,
    spreadsheetLoading,
    spreadsheetData,
    importedId,
    csvColumns,
    selectedCommentColumn,
    selectedAttributeColumns,
    canImport,
    setInputType: handleInputTypeChange,
    getInputType,
    setCsv: handleCsvChange,
    setSpreadsheetUrl,
    setSelectedCommentColumn,
    setSelectedAttributeColumns,
    setCsvColumns,
    importSpreadsheet: handleImportSpreadsheet,
    clearSpreadsheetData: handleClearSpreadsheetData,
  };
}
