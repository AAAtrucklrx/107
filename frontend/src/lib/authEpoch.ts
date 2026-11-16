// In-memory only. Late responses from an earlier verified identity cannot log out its successor.
let epoch = 0;
export const authEpoch = () => epoch;
export const advanceAuthEpoch = () => { epoch += 1; };
