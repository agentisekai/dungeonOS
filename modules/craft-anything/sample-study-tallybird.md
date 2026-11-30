# Study notes: tallybird (a made-up command-line word counter)

## What it does
- Running `tallybird count FILE` prints the number of words in FILE as one line.
- Running `tallybird count FILE --lines` prints the number of lines instead of words.
- Running `tallybird top FILE` prints the five most frequent words, one per line, most frequent first.
- Running `tallybird top FILE --n 3` prints three words instead of five.
- The top command splits text into words the same way the count command does.

## Limits and errors
- A file that does not exist makes every command print "no such file" and exit with code 2.
- An empty file makes `tallybird count` print 0.
- The top command treats upper and lower case as the same word.

## How I studied it
- I ran version 1.4 on three small text files.

## Seen in its source (do not reuse)
```
words = re.findall(r"[a-z']+", text.lower())
for w in words: tally[w] = tally.get(w, 0) + 1
```
