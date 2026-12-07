Create an AI Connection of kind *Anthropic* and set:

- **Model**: the model to use, for example `claude-opus-5-5`.
- **API key**: an API key of the Anthropic Console.
- **URL**: only needed to go through a proxy or gateway; leave it empty to call
  the Anthropic API.
- **Maximum Tokens**: the maximum length of each answer, thinking included.
- **Effort**: how much the model thinks before answering. Leave it empty to use
  the default of the model.

The temperature of the connection is not used: current Claude models do not
accept sampling parameters.
