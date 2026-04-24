# Snakefish

It's [[https://stockfishchess.org/][Stockfish]], but for Battlesnake!

The only relevant file here is `snakefish.py`. Everything else is an artifact from other attempts, the previous repo, etc.

## How does it work?

It simulates the future for as long as possible before sending a `/move` to the server. It uses AB Pruning to cut down on the number of future possibilities. In a usual game it can go to about a depth of 5 before timing out.

## Scoring

To give a score for the current position (equivalent to material advantage and chess heuristics), Snakefish evaluates the current position with a number of metrics:

- Health
- Mobility
  - Increasing Snakefish's mobility
  - Restricting opponent's mobility
- Food distance

It chooses the move that maximizes both its own and the opponents score, because a rational opponent won't blunder intentionally (do not play Hope Chess). 

## Why did it lose?

I did not have enough time to set up an arena of four Snakefish opponents fighting each other, or Snakefish versus other snakes on [[https://github.com/BattlesnakeOfficial/awesome-battlesnake][awesome-battlesnake]] to have parameter fine-tuning, simulating thousands and thousands of games.

Also, most of my deaths were because of compute times. Snakefish would sometimes time out of compute, resulting in a default `/move` that resulted in a bad move, such as into another snake or the wall or itself. Snakefish reserves 150ms for Cloudflare to send a response to the server, but sometimes it would take longer. Most responses took 400-450 milliseconds to get back to the server, but the occasional 500 timeout would occur. Unfortunately, there is no way to predict when it will happen.

One death was because of parameter fine tuning, where Snakefish avoided an apple and starved to death as a result. I have no idea why. The second death was because the search depth was too low, and the evaluation weights are not tuned so it made a wrong choice.
