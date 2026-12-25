# Writes this folder's R data files: `Rscript make.R` in this folder, with
# data.table, tibble, readr and bit64 installed. The data is made up.
suppressPackageStartupMessages({
  library(data.table); library(tibble); library(readr); library(bit64)
})

fixations <- data.frame(
  uniform_id = factor(rep(c("en_1", "he_2"), each = 3)),
  trialid = 1, itemid = 3L, fixid = rep(1:3, 2),
  start = c(0, 210, 400, 5, 300, 520), dur = c(200L, 180L, NA, 250L, 200L, 190L),
  xs = c(100.5, 200, 300, 120, 220, NA), ys = 150, ianum = rep(1:3, 2),
  ia = c("The", "caf\u00e9", "\"q\"", "\u05e9\u05dc\u05d5\u05dd", NA, "b"),
  blink = c(TRUE, FALSE, NA, FALSE, FALSE, TRUE)
)
fixations$day <- as.Date("2024-03-01") + 0:5
fixations$at <- as.POSIXct("2024-03-01 10:00:00", tz = "UTC") + 0:5
fixations$big <- as.integer64("9007199254740993") + 0:5
words <- data.frame(
  trialid = 1, word_id = 1:3, word = c("The", "cat", "sat"),
  left = c(0, 100, 200), right = c(90, 190, 290), top = 100, bottom = 200
)

# One table, as data.frame, data.table and readr tibble hold it.
saveRDS(fixations, "fixations.rds")
saveRDS(as.data.table(fixations)[, z := 1:6], "data_table.rds")
csv <- tempfile()
write_csv(fixations, csv)
saveRDS(read_csv(csv, show_col_types = FALSE), "readr.rds")
nested <- as_tibble(fixations)
nested$samples <- list(1, 2, 3, 4, 5, "a")
nested$box <- matrix(1:12, 6)
saveRDS(nested, "nested.rds")
saveRDS(list(en_1 = fixations[1:3, ], he_2 = fixations[4:6, ]), "list.rds")
saveRDS(1:3, "vector.rds")
saveRDS(words, "ascii.rds", ascii = TRUE)

# A session's workspace: two tables among functions and other objects.
clean <- function(x, ...) {
  y <- lapply(x, function(z) if (is.na(z)) NULL else switch(z, a = 1, b = {2}))
  for (i in 1:10) while (TRUE) break
  y[[1]]$b <- 3
  tryCatch(y, error = function(e) e)
}
clean <- compiler::cmpfun(clean)
fitted <- compiler::cmpfun(lm)
settings <- new.env()
assign("cutoff", 80, settings)
setClass("Reader", representation(id = "character"))
reader <- new("Reader", id = "en_1")
total <- sum
model <- xs ~ start
save(clean, fitted, settings, reader, total, model, fixations, words,
     file = "workspace.RData")
