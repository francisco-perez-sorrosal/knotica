import { serverBuild } from "./serverBuild";

/** The start in the reader's own time; text that is no time is shown as itself. */
function startedWords(startedAt: string): string {
  const at = new Date(startedAt);
  return Number.isNaN(at.getTime()) ? startedAt : at.toLocaleString();
}

/**
 * The answering server's version, beside the brand, with the time its process
 * started one hover away: a server keeps the code it started with, so the two
 * together say whether it has been restarted since a release. Nothing is drawn
 * until a server has named its build.
 */
export function BuildBadge() {
  const build = serverBuild();
  if (!build) return null;
  return (
    <span
      class="build-version"
      title={`Server running since ${startedWords(build.started_at)}`}
    >
      {build.version}
    </span>
  );
}
