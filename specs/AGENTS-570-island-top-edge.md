# AGENTS-570：mata island 游標貼到螢幕最頂端時視窗維持展開不閃動

## 結論

1. **問題根因**：`currentHitRect()` 上緣對齊 panel 與螢幕上緣（`y = bounds.maxY = 380`），但原先 `syncPointer`、`handlePointerMove`、`hitTest` 三處皆使用 `NSRect.contains`，其對上邊界為開區間（`y < maxY`），導致游標貼到螢幕頂端（`y = 380`）時被誤判為離開，觸發 `240ms` 收起計時並在微動回 `y < 380` 時重複進出閃動。
2. **共用 hit 判斷**：於 `IslandGeometry` 新增共用純函式 `hitContains(_:point:allowTopOvershoot:)` 與 `isPointOnUpperScreen(screenPoint:panelFrame:screens:)`，並透過 `IslandTrackingHostView.isHitPointInside(_:rect:panelFrame:screens:)` 統一供 `syncPointer`、`handlePointerMove`、`hitTest` 三個使用點呼叫。
   - **左、右、下邊界**：維持與 `NSRect.contains` 相同的嚴格判斷（`minX <= x < maxX`、`y >= minY`），透明區點擊穿透不變。
   - **上邊界與超出上緣**：上緣（`y == maxY`）算在內，且在上方沒有其他螢幕時容許 `y > maxY` 仍算在內；多螢幕環境若上方有另一個螢幕且游標位於該上方螢幕內，則判定為在外。
   - **`hitTest(_:)` 頂緣處理**：當 `isHitPointInside(local)` 為 `true` 且 `local.y >= bounds.maxY` 時，將傳給 `super.hitTest` 的 `y` 夾至 `bounds.maxY - 0.5`，避免 AppKit 原生 `NSView.hitTest` 因 `NSPointInRect` 上緣開區間而回傳 `nil`。
3. **`NSTrackingArea` `mouseExited` 保護**：`NSTrackingArea` 在頂端 `y = 380` 觸發 `mouseExited(with:)` 時，會轉交給 `handlePointerMove(pointInView:)`，經由共用 `isHitPointInside` 判定仍為在內，因此不會誤判離開。

## Flow

```
游標位置 → 共用的 hit 判斷（上緣算在內，超出上緣也算在內）
  ├─ 在內 → 維持展開，取消收起計時
  └─ 在外（左、右、下）→ 240ms 後收起
```

## BDD

- S01：貼到頂端不收起
  GIVEN: island 已展開，游標在 island 的水平範圍內
  WHEN: 游標移到螢幕最頂端並停留或左右移動
  THEN: island 維持展開
  AND: 不會重複觸發進入與離開

- S02：收起狀態從頂端進入
  GIVEN: island 是收起狀態
  WHEN: 游標直接貼著螢幕頂端移到 island 上
  THEN: island 展開一次

- S03：真的離開仍會收起
  GIVEN: island 已展開
  WHEN: 游標從左、右或下方離開
  THEN: 240ms 後收起
  AND: 透明區仍可點到底下的視窗
