import { cleanup, render, screen } from "@testing-library/preact";
import { afterEach, describe, expect, it } from "vitest";

import { ArmedButton } from "../ArmedButton";

/**
 * A short visible label can leave a control's accessible name ambiguous when
 * several such controls share a screen, and an armed control's consequence is
 * told beside it rather than in it. Two optional props let a caller say both;
 * without them the button reads exactly as it always has.
 */

afterEach(cleanup);

const noop = () => {};

function armedButton(
  extra: { ariaLabel?: string; describedBy?: string } = {},
  armed = false,
) {
  return render(
    <>
      <ArmedButton
        armed={armed}
        busy={false}
        label="Make default"
        armedLabel="Make atlas the default"
        busyLabel="Making atlas the default…"
        onArm={noop}
        onConfirm={noop}
        onCancel={noop}
        {...extra}
      />
      <p id="consequence">This makes atlas the configured default.</p>
    </>,
  );
}

describe("ArmedButton's accessible name and description", () => {
  it("is named by its visible label and described by nothing when given neither", () => {
    armedButton();
    const button = screen.getByRole("button", { name: "Make default" });
    expect(button.hasAttribute("aria-label")).toBe(false);
    expect(button.hasAttribute("aria-describedby")).toBe(false);
  });

  it("takes the accessible name it is given while its visible text stays the label", () => {
    armedButton({ ariaLabel: "Make atlas the default" });
    const button = screen.getByRole("button", {
      name: "Make atlas the default",
    });
    expect(button.textContent).toBe("Make default");
  });

  it("is described by the element whose id it is given", () => {
    armedButton({ describedBy: "consequence" }, true);
    const button = screen.getByRole("button", {
      name: "Make atlas the default",
    });
    expect(button.getAttribute("aria-describedby")).toBe("consequence");
    expect(
      screen.getByRole("button", {
        description: "This makes atlas the configured default.",
      }),
    ).toBe(button);
  });
});
