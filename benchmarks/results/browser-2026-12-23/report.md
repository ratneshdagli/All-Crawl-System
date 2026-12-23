# Browser benchmark

24 scripted tasks on a local test site; the site decides pass or fail. No model is involved.

| Tool | Passed | Median s per task | Characters read per task (median) |
|---|---|---|---|
| acs | 24/24 | 7.6 | 1,339 |
| playwright | 24/24 | 6.3 | 1,329 |
| devtools | 23/24 | 0.6 | 697 |

| Task | acs | playwright | devtools |
|---|---|---|---|
| Plain button | pass | pass | pass |
| Form | pass | pass | pass |
| Native select | pass | pass | pass |
| Custom dropdown | pass | pass | pass |
| Checkbox and radio | pass | pass | pass |
| Shadow DOM | pass | pass | pass |
| Same-origin frame | pass | pass | pass |
| Cross-origin frame | pass | pass | pass |
| Cookie wall | pass | pass | pass |
| Far below | pass | pass | pass |
| Lazy list | pass | pass | **fail** |
| Late content | pass | pass | pass |
| Disabled then enabled | pass | pass | pass |
| Confirm dialog | pass | pass | pass |
| Prompt dialog | pass | pass | pass |
| Rich text box | pass | pass | pass |
| Framework input | pass | pass | pass |
| Autocomplete | pass | pass | pass |
| Submit with Enter | pass | pass | pass |
| Real click required | pass | pass | pass |
| Hover menu | pass | pass | pass |
| Drag and drop | pass | pass | pass |
| File upload | pass | pass | pass |
| Opens a new tab | pass | pass | pass |
