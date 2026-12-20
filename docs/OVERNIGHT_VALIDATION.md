# Overnight validation

Night of 19 to 20 December 2026. Times are local (UTC+3). Every section says whether its data is **real**, **archived real** or **synthetic**.

## Automated tests

| When | Result |
|---|---|
| Before any change | 191 passed |
| After the work | 243 passed: the same 191 unchanged, 4 for the recorder, 48 for the engineering core |

## Physical tests on forge-pi (real)

| Test | Result |
|---|---|
| Localization objective with the PC helper | Hardware found, UWB read once, IMU work continued, waited for new data. 23 s in total |
| UWB tag | 20 packets in 4 s, no usable range (`T2_PACKETS_NO_USABLE_RANGES`) |
| Service without a terminal | Parent process 1. A second start is refused |
| Idle cost of the service with IMU monitoring | 1.1 % of one core over 60 s, 48 MB |
| PC helper through the tunnel | Answers with the token, 401 without it |
| PC side killed without warning | Token file and tunnel removed, service kept running |
| Service killed (SIGKILL) during an experiment | Experiment marked `INTERRUPTED`, step repeated after restart, objective completed |
| Understanding an objective with the Pi's own model | First try failed: both calls timed out at 60 s. After a fix, correct answers in 98 s and 91 s, model unloaded afterwards |
| Recorder | 0.8 % CPU, 20 MB, 50 Hz samples. Gave way to each assistant session and resumed |

## Experiments

### 1. Archived gyro windows from the evening (archived real, objective 1)

93 windows of 1 s. The first design chose the current method itself, so the final test compared it with itself (RMS 0.0647 °/s on 24 windows, 1.497 °/s without correction). This says the correction works, but not whether a better one exists. The engine now always tests a challenger.

### 2. Accelerometer rest vector (real, objective 2, Pi only)

| Solution | RMS on 27 withheld windows |
|---|---|
| `ema(147, history)` | 0.000784 g |
| Current method | 0.000886 g |

Ratio 0.885, 95 % interval 0.843 to 0.957, held for 2 minutes. The difference is clear but only 0.0001 g, so it has little practical value.

### 3. Gyro bias held for 10 minutes (real, objective 4, main experiment)

235 windows over 1.6 h, temperature span 1.2 °C. 60 solutions on 83 development windows, finalists on 59 later ones, one final test on 59 withheld windows.

| Solution | RMS error | Error without window noise |
|---|---|---|
| `blend(0.5, ema(210, history), mean(last(20, history)))` | 0.02539 °/s | 0.00899 °/s |
| Current: `median(last(5, history))` | 0.02819 °/s | 0.01519 °/s |
| No correction | 1.49919 °/s | 1.49900 °/s |

`IMPROVED`: ratio 0.9007, 95 % interval 0.8434 to 0.9673. The plan was written down before the data was seen. The plain `mean(last(20, history))` was practically equal on development data (0.02531 against 0.02529) but was not a finalist. Of 6 model proposals 2 were invalid and none was among the best.

**Recheck on later data (real, frozen solution).** 1,075 windows over 6.4 h, temperature span 0.6 °C: 0.02575 against 0.02839 °/s, ratio 0.907, 95 % interval 0.894 to 0.920, `IMPROVED`. Bootstrap blocks of 30 and 90 windows instead of 3 give practically the same interval. The recheck was planned for 700 windows and ran at 1,342, because the PC was in standby. The data was not looked at in between.

**Exploratory, done after the recheck.** On the same period `mean(last(20, history))` gave 0.02578 °/s, ratio 0.999 to the frozen solution (0.997 to 1.002). The simpler method is therefore recommended. Averaging the whole history gave 0.02773 °/s and adding temperature compensation 0.02631 °/s.

### 4. The earlier mean against median result (archived real)

The evening trial gave 0.0256 °/s for the mean and 0.0246 °/s for the median on 3 windows. The noise of one such window is about 0.040 °/s. That trial cannot rank the two.

## Synthetic checks with a known true bias

Both checks were repeated after the last change to the engine. These are the repeated results.

| Check | Result |
|---|---|
| False claims, 320 datasets | None "improved" among the 86 cases where the challenger was not truly better. With 86 cases, a false-claim rate of up to about 3 % cannot be ruled out |
| Constant bias, longer averaging is better | Found in 79 of 80 |
| Temperature-dependent bias | Found in 80 of 80 |
| Random drift | Improved 16, no measurable improvement 46, regression 18. In 27 of the 46 the challenger was in fact better, so the engine is cautious here |
| Model proposals at the same budget, 12 datasets | 2 better, 9 same, 1 worse, median error ratio 1.0. **No reliable benefit from the model** |

## Local models

| Measure | Qwen3 4B on the PC | Qwen3 1.7B on the Pi |
|---|---|---|
| Understanding one objective | about 0.6 s (7 s with loading, 81 s on the very first load) | 91 and 98 s with loading |
| Objectives used to tune the prompt | 7 of 7 (2 of 7 before) | not run |
| Unseen objectives | 9 of 10 | not run. 2 of 2 in the physical test |
| Valid solution proposals | 5 of 6, in 4.2 s | not used |

The one miss refused a valid accelerometer objective. The unseen questions were written by the developer of the prompt, so other people's wording may score lower.
