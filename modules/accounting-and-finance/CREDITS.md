# Credits

Rebuilt 2026-11-29 (round 4) from the built-in pack accounting-and-finance. Starter file: in/ledger.csv, one table with both sides (source is books or bank; columns source, tx_id, date, description, amount, currency). Scripts read every row, match books against bank per transaction, total each side, find the month and the rows outside it, and place books lines by a keyword table. One kind of model room places an entry the table cannot place: one entry, one label. Every row is a fingerprinted piece and every figure one labelled line; the summary is those lines and rows pasted by id and read back under the quote lock, so no model room types a figure or a ledger line. A second look marks only. Nothing is approved or paid: the receipt computes ready_to_close, counts every known failure, and approved and payment_sent are always false.

This module carries no third-party code or text: its rooms, scripts and sample were written for dungeonOS.
