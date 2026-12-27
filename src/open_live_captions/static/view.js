import { keepAwake } from "./awake.js";
import { addDisplayControls, CaptionView } from "./captions.js";

const view = new CaptionView();
addDisplayControls(view);
view.connect();
keepAwake();
