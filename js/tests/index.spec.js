import { test, expect } from "@playwright/test";

async function connect(page) {
  await page.goto("/dist/index.html");
  await page.evaluate(async () => {
    const { FileSystem } = await import("/dist/esm/index.js");
    window.fs = await FileSystem.connect();
  });
}

test("exclusive commits race on separate connections and persist across reload", async ({
  page,
}) => {
  await connect(page);
  const winner = await page.evaluate(async () => {
    const { FileSystem } = await import("/dist/esm/index.js");
    const second = await FileSystem.connect();
    const a = await fs.writer("indexeddb://orders/today", true);
    const b = await second.writer("orders/today", true);
    await a.write(Uint8Array.of(1));
    await b.write(Uint8Array.of(2));
    const results = await Promise.allSettled([a.commit(), b.commit()]);
    const winners = results.filter((r) => r.status === "fulfilled");
    const losers = results.filter((r) => r.status === "rejected");
    if (
      winners.length !== 1 ||
      losers.length !== 1 ||
      losers[0].reason.code !== "already_exists"
    ) {
      throw new Error(JSON.stringify(results));
    }
    a.free();
    b.free();
    fs.free();
    second.free();
    return results[0].status === "fulfilled" ? 1 : 2;
  });
  await connect(page);
  expect(
    await page.evaluate(async () => [...(await fs.catFile("orders/today"))]),
  ).toEqual([winner]);
});

test("directories, empty files and ranges respect database boundaries", async ({
  page,
}) => {
  await connect(page);
  await page.evaluate(async () => {
    await fs.mkdir("reports/daily/nested", true);
    await fs.pipeFile("reports/daily/nested/a", Uint8Array.of(4, 5, 6, 7));
    await fs.pipeFile("reports/daily/empty", new Uint8Array());
    await fs.cpFile("reports/daily/nested/a", "archive/copy");
  });
  expect(await page.evaluate(() => fs.ls("reports/daily"))).toEqual([
    { name: "reports/daily/empty", size: 0, type: "file" },
    { name: "reports/daily/nested", size: 0, type: "directory" },
  ]);
  expect(
    await page.evaluate(async () => [
      ...(await fs.catFile("archive/copy", -3, -1)),
    ]),
  ).toEqual([5, 6]);
  expect(
    await page.evaluate(async () => {
      const reader = await fs.open("archive/copy");
      await reader.seek(2);
      await fs.pipeFile("archive/copy", Uint8Array.of(9));
      const snapshot = [...(await reader.read(8))];
      await reader.close();
      reader.free();
      return snapshot;
    }),
  ).toEqual([6, 7]);
  expect(
    await page.evaluate(async () => {
      const failures = [];
      for (const operation of [
        () => fs.rmdir("reports"),
        () => fs.catFile("reports/daily"),
        () => fs.mkdir("reports/missing/sub"),
        () => fs.mkdir("reports/daily/empty/sub", true),
        () => fs.catFile("absent/path"),
        () => fs.writer("reports"),
        () => fs.rmFile("../unsafe"),
      ]) {
        try {
          await operation();
          failures.push("success");
        } catch (e) {
          failures.push(e.code);
        }
      }
      await fs.rmFile("archive/copy");
      await fs.rmdir("archive");
      return { failures, names: (await fs.ls()).map((x) => x.name) };
    }),
  ).toEqual({
    failures: [
      "invalid",
      "is_a_directory",
      "not_found",
      "not_a_directory",
      "not_found",
      "is_a_directory",
      "invalid",
    ],
    names: ["reports"],
  });
});

test("dropping and aborting writers leave the old value visible", async ({
  page,
}) => {
  await connect(page);
  expect(
    await page.evaluate(async () => {
      await fs.pipeFile("db/record", Uint8Array.of(8));
      for (const action of ["abort", "free"]) {
        const writer = await fs.writer("db/record");
        await writer.write(Uint8Array.of(9));
        if (action === "abort") await writer.abort();
        writer.free();
      }
      const fresh = await fs.writer("unused/unpublished", true);
      await fresh.write(Uint8Array.of(10));
      fresh.free();
      return {
        stored: [...(await fs.catFile("db/record"))],
        dbs: (await fs.ls()).map((x) => x.name),
      };
    }),
  ).toEqual({ stored: [8], dbs: ["db"] });
});
