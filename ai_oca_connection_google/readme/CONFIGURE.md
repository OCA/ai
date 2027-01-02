Create an AI Connection of kind *Google* and set:

- **Model**: the model to use, for example `gemini-helium`.
- **API key**: an API key of Google AI Studio.
- **URL**: only needed to go through a proxy or gateway; leave it empty to call
  the Gemini API.
- **Maximum Tokens**: the maximum length of each answer, thinking included.
- **Thinking Level**: how much a Gemini 3 or newer model thinks before
  answering. Not every model supports every level. Leave it empty to use the
  default of the model.

The temperature of the connection is not used: Google advises removing it from
all requests, and its latest models ignore it.
