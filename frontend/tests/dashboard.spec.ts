import { test, expect } from "@playwright/test";

test("dashboard refreshes hotel data every seven minutes", async ({page})=>{
  await page.clock.install();
  let requests = 0;
  await page.route("**/api/hotel", route => route.fulfill({
    json: {hotel: {name: "Hotel " + ++requests, city: "Pune", state: "Maharashtra"}}
  }));
  await page.goto("/");
  const name = page.locator(".property strong");
  await expect(name).toBeVisible();
  const initial = requests;
  await page.clock.fastForward(6 * 60 * 1000);
  expect(requests).toBe(initial);
  await page.clock.fastForward(60 * 1000);
  await expect(name).toHaveText("Hotel " + (initial + 1));
  await page.clock.fastForward(7 * 60 * 1000);
  await expect(name).toHaveText("Hotel " + (initial + 2));
});

test("property data, mobile layout and private views",async ({page})=>{
  await page.goto("/");
  await expect(page.getByRole("button",{name:"Start Call"})).toBeVisible();
  await expect(page.getByRole("button",{name:"Mute"})).toBeDisabled();
  await expect(page.locator(".property strong")).toBeVisible();
  await page.screenshot({path:"test-results/home.png"});
  await page.setViewportSize({width:375,height:810});
  for(const name of ["AI Receptionist","Hotel Overview","Bookings","Callback Requests"]){
    await page.getByRole("button",{name,exact:true}).click();
    if(name==="Hotel Overview") await expect(page.getByText("Amenities",{exact:true})).toBeVisible();
    if(name==="Bookings" || name==="Callback Requests"){
      await expect(page.getByLabel("Staff key")).toBeVisible();
      await expect(page.locator("table")).toHaveCount(0);
    }
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  }
  await page.getByLabel("Staff key").fill("invalid");
  await page.getByText("Unlock").click();
  await expect(page.locator("main [role=alert]")).toBeVisible();
});

test("read-only staff queries and locking",async ({page})=>{
  test.skip(!process.env.DASHBOARD_KEY);
  await page.goto("/");
  await page.getByRole("button",{name:"Bookings"}).click();
  await page.getByLabel("Staff key").fill(process.env.DASHBOARD_KEY!);
  await page.getByText("Unlock").click();
  await expect(page.locator("table")).toBeVisible();
  await page.getByLabel("Reservation type").selectOption("table");
  await page.getByLabel("Status").selectOption("confirmed");
  await page.getByLabel("Search").fill("unmatched-test-00000");
  await expect(page.getByText("No matching records")).toBeVisible();
  await page.getByRole("button",{name:"Refresh"}).click();
  await page.getByRole("button",{name:"Callback Requests"}).click();
  await expect(page.getByText("Created · IST")).toBeVisible();
  await page.getByRole("button",{name:"Lock staff views"}).click();
  await expect(page.locator("table")).toHaveCount(0);
});

test("connection failure resets the controls",async ({page})=>{
  await page.route("**/api/token",route=>route.fulfill({status:503}));
  await page.goto("/");
  await page.getByText("Start Call").click();
  await expect(page.locator("main [role=alert]")).toContainText("unavailable");
  await expect(page.getByText("Start Call")).toBeVisible();
});

test("optional LiveKit call with silent virtual microphone",async ({page,context})=>{
  test.skip(!process.env.TEST_ROOM);
  await context.grantPermissions(["microphone"]);
  await page.addInitScript(()=>{
    navigator.mediaDevices.getUserMedia = async ()=>{
      const ctx = new AudioContext();
      const sink = ctx.createMediaStreamDestination();
      const silence = ctx.createConstantSource();
      silence.offset.value = 0;
      silence.connect(sink);
      silence.start();
      const mic = sink.stream.getAudioTracks()[0];
      Object.defineProperty(window, "testMic", {value:mic, configurable:true});
      return sink.stream;
    };
  });
  await page.goto("/");
  await page.getByText("Start Call").click();
  await expect(page.locator(".Arya p")).toContainText("Arya",{timeout:40000});
  await expect(page.getByText("Listening",{exact:true})).toBeVisible({timeout:30000});
  await page.getByRole("button",{name:"Mute",exact:true}).click();
  await expect(page.getByRole("button",{name:"Unmute"})).toBeVisible();
  await page.getByText("End Call").click();
  await expect(page.getByText("No conversation yet")).toBeVisible();
  await expect(page.getByText("00:00")).toBeVisible();
  await expect.poll(()=>page.evaluate(()=>Reflect.get(window,"testMic").readyState)).toBe("ended");
});
