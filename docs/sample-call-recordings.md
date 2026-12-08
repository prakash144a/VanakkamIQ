# Example calls on the website: voices and (optional) real recordings

The website's example calls (home page and each `/for/...` page) are made by `scripts/sample_calls.py`. Every line
is spoken by OpenAI's conversational audio model (`gpt-audio`), which sounds like a person on the phone rather than
a narrator:

- **VanakkamIQ's lines**: the product's voice, `marin`.
- **Each caller**: their own voice and character, set in `app/admin/static/site/calls.json` (`caller_voice`,
  `caller`), for example "David, a man in his forties calling a plumber late at night; worried and a little hurried".

The model is asked to say each line word for word; the script checks its transcript against the line and retries
until they match. Then it adds a phone-line sound to the caller, sets natural pauses and writes the caption timings
into `calls.json`. To change a call: edit its lines or the caller's character in `calls.json` and run
`python scripts/sample_calls.py <call>`.

**Optional:** a real person's recording can replace any caller line, as below.

## How to record

- A quiet room, phone held normally, as if on a call. A phone's voice-memo app is fine.
- Say each line **naturally, the way you'd say it on the phone**, not read out. Small hesitations are good. It
  doesn't need to match the words exactly, but keep the meaning (the captions show the written words), and keep
  the numbers, names and times as written.
- One file per line, about half a second of quiet before and after.
- Save as **WAV** (any sample rate, mono or stereo). Voice memos are usually `.m4a`: export or convert to WAV
  (or send the files and they'll be converted).
- Use the names as written: they're made up. Don't use real customers' details.
- Each speaker should be someone happy for their voice to be on the public website.

Put the files here (this folder is git-ignored):

```
recordings/sample-calls/<call>/caller-1.wav
recordings/sample-calls/<call>/caller-2.wav
...
```

Then run `python scripts/sample_calls.py <call>` from the repo root and listen to
`app/admin/static/site/calls/<call>.wav`.

## The lines

### `restaurant`: Dhivya (woman), ordering her usual at Chennai Spice House
1. Hi! Yes, please. Can you make it medium spicy? And add a mango lassi.
2. Pickup, around seven fifteen.
3. No, that's it. Thank you!

### `grocery`: Karthik (man), calling Madurai Fresh Market
1. Hi, do you have fresh curry leaves today? And the ten-pound bag of Sona Masoori rice?
2. Yes, please. Two bunches of curry leaves and one bag of rice. I'll come by around five.
3. It's Karthik.
4. No, that's all. Thanks!

### `plumber`: David (man), a leak at night, calling Evergreen Plumbing
1. Hi, my water heater is leaking. There's water all over the garage floor.
2. It's 4512 Maple Lane, in Bothell.
3. David. And yes, this number's fine.
4. No, that's it. Thanks.

### `auto`: Meera (woman), calling Lakeside Auto Care
1. Hi, how much is an oil change? And do I need an appointment?
2. Great. Also, I dropped off my Camry this morning for brakes. Is it ready yet?
3. Sure, it's Meera.
4. Yes, it is.

### `office`: Arjun Mehta (man), calling Iyer & Associates (tax office)
1. Hi, I'd like to get my taxes done this year. What do I need to bring?
2. Okay. Can I talk to Kavya? She did my taxes last year.
3. It's Arjun Mehta.
4. Yes, it is.

### `venue`: Revathi (woman), calling Lotus Banquet Hall
1. Hi, I'm planning my daughter's engagement in March, about a hundred and fifty guests. Is your hall big enough?
2. Lovely. Is it free on Saturday, March fourteenth?
3. Sure, it's Revathi.
4. Yes, that's right.

The home page plays `restaurant`, `plumber` and `office`; each `/for/...` page plays its own.
