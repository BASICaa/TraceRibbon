# Reviewing the checkout example

[Try the two-stop tour](https://basicaa.github.io/TraceRibbon/) · [Watch the recorded replay](https://basicaa.github.io/TraceRibbon/replay.html) · [Review the packaging PR](https://github.com/BASICaa/TraceRibbon/pull/1)

Use this example to verify the Windows installer archive. Extract the ZIP and open `examples/delivery-tour.html` offline. Start at checkout, advance to fee, open the evidence and inspect checkout. Returning should restore fee.

Run the included Shop example on the canvas. Approve only the reviewed `test_delivery.py` fixture. Compare the two calls to parcel.fee.

| Basket | Credit | Value passed to fee | Delivery |
| --- | --- | --- | --- |
| $55 | $0 | $55 | $0 |
| $55 | $8 | $47 | $6 |

The tour explains the subtraction in orders.py. The replay shows the observed amounts. The ZIP should preserve both the offline tour and the Python inputs to the recording. The recording itself lives on GitHub Pages.
