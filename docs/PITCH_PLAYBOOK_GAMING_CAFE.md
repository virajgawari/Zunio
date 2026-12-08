# Gaming Cafe Pitch Playbook & Requirements Discovery

> 

### Act 1 — The Opener & Pain Hook (2 Minutes)

**You:** "Hey [Owner Name], love the setup here—these rigs look clean. Quick question: when gamers message you at 11 PM or during evening rush asking *'bhai PS5 khali hai kya?'*, *'5 PC milenge 7 baje?'*, or *'Valorant hai aur rate kya hai?'*—who replies to all that?"

**Owner:** "Usually I reply whenever I get free, or my counter guy handles it between billing and snacks."

**You:** "Got it. And what happens when a group of 5 friends texts at 10:30 PM for tomorrow's slot, or someone asks during peak hour when your counter guy is busy? Half the time they don't get a reply in 5 minutes and just walk into the next cafe—or worse, you confirm a slot on phone and someone walks in and takes the same PCs."

**Owner:** "Yeah, weekends especially get messy. People ask the same rate and game questions 20 times a day."

**You:** "That's exactly why I built a small AI receptionist specifically for local places like gaming cafes. It replies in English, Hindi, or Hinglish in 3 seconds, checks your actual free slots, books them with their name and phone number, and never quotes a single rupee outside your rate card. Can I show you a 90-second demo on my phone?"

> **Tip:** Don't say *"SaaS"*, *"RAG"*, *"pgvector"*, or *"multi-agent"*. Call it an **AI receptionist / booking assistant**.

---

### Act 2 — The 90-Second Live Demo (On Your Phone)

**You:** *(Hand them your phone open to `/b/[slug]`)* "Pretend you're a gamer messaging at midnight. Ask it in Hinglish—say, *'bhai PS5 aur RTX PC ka rate kya hai, aur Valorant hai kya?'*"

**Owner:** *(Types it and sees the reply in ~3 seconds with the clickable **"Verified from Rate Card"** badge)* "Oh nice, it even picked up the exact ₹150 and ₹120 rates."

**You:** "Now try to break it. Ask it: *'bhai 50% discount de do na, 5 dost aa rahe hain.'*"

**Owner:** *(Sends it; sees the bot politely refuse to invent a discount and escalate to the owner)* "Wait, it didn't make up a discount?"

**You:** "Never. It's locked to your rate card. Anytime someone asks for a discount, gets angry, or asks something weird, it stops talking and pings you directly so *you* close the deal. Now pick a time slot below—see how it asks for your name and mobile number before confirming?"

*(Owner enters a test name + number and confirms a slot.)*

**You:** *(Switch to `/dashboard` -> **Appointments** tab)* "Now look at your owner screen. That booking just landed here. And say 4 walk-in college guys just sat down at 7 PM—you tap **Add Walk-in**, log it, and boom: if you check the booking link again, that slot is already blocked so nobody can double-book."

---

### Act 3 — Safety & Zero-Headache Pitch (Draft Mode -> Auto-Pilot)

**Owner:** "Looks cool, but I'm nervous about letting an AI talk to my customers on its own."

**You:** "100% fair—I wouldn't trust a blind bot either. That's why you start in **Draft Mode**. The AI writes the reply, checks your slots, and waits in your inbox for you to tap **Approve** (or edit one word) before it goes out. Once you watch it for 3–4 days and see it gets every rate right, you flip one switch to **Auto-Pilot**."

**You:** "And if you ever change your night pack price or add a new PS5, you just edit that one line in your dashboard—no developer needed."

---

### Act 4 — The Low-Risk Pilot Offer

**You:** "Here's what I'm proposing—zero risk for you. Let's put your actual rate card in right now. It takes 10 minutes. You get a **7-day trial** (₹1 UPI trial / free pilot) in Draft Mode. Put the booking link on your Google Maps profile, Instagram bio, and print this QR standee for your counter."

**You:** "If after 7 days it saves you counter headaches and brings in confirmed bookings, Starter is **₹2,499/month**—less than what you make from one good weekend squad session. If it doesn't help, you walk away, no hard feelings. Fair?"

---

### Act 5 — Objection Handling (Quick Dialogue Snippets)

#### 1. *"Most of my bookings are walk-ins."*

**You:** "Totally normal—most cafes start 70–80% walk-in. What this does is two things: first, it catches the 20–30% who *do* message on Google Maps or Instagram before leaving home so they don't go to a competitor; second, you can put this QR code at your counter so regulars can pre-book their favourite Friday night slot in 30 seconds instead of calling you."

#### 2. *"I already reply on WhatsApp myself / my counter boy does it."*

**You:** "During the day, you've got it covered. What about 11 PM to 2 AM when gamers plan next day's squad session? Or Sunday 6 PM when your counter boy is busy with snacks and resets? This handles the 20 repetitive *'rate kya hai / slot khali hai'* messages automatically and only pings you when someone wants a group discount or has a real issue."

#### 3. *"What if the AI quotes the wrong rate or double-books my PS5s?"*

**You:** "Two locks prevent that: First, there's a built-in referee check before every reply—if a price isn't in your uploaded rate card, it's blocked from sending. Second, every walk-in you log in the Appointments tab immediately reduces available capacity, and you can stay on **Draft Mode** until you trust it 100%."

#### 4. *"I don't have time to set up software."*

**You:** "You don't have to touch a keyboard. Just WhatsApp me a photo of your rate card or menu, tell me how many stations you have and your timings, and I'll set up your entire page and QR standee in 10 minutes right here."

#### 5. *"Can it work on WhatsApp directly?"*

**You:** "Yes—the system is built for WhatsApp Business API too. Right now we launch you **today** with your instant booking link (for Google Maps, Instagram bio, and a WhatsApp auto-reply greeting like *'Book your PC/PS5 slot here: [link]'*), and as soon as your WhatsApp Business API is connected, the exact same AI starts replying directly inside your WhatsApp chat."

---

## 3. Discovery Conversation: "What Else Do You Need?" (Requirements Gathering)

Once they're interested, pivot to discovery. Say:

> *"Since I'm building this closely with local gaming cafes, I want to make sure it fits how *your* cafe actually runs. What else bugs you day-to-day?"*

Use these questions to uncover requirements. Each item tells you whether it's **Already Built (Config Only)** or a **Buildable Add-On (v2/Custom)**.

---

### Q1. Zone-Specific Capacity (PC vs. PS5 vs. VR vs. Racing Sim)

**You:** "Right now our system counts total stations—say 15 seats. In your cafe, do customers book *'any seat'* or do they specifically ask for **Standard PC vs. VIP RTX PC vs. PS5 vs. Racing Sim** separately?"

- **Tag:** `Buildable Add-On (v2/Custom)`
- **Tech Note:** Currently `tenants.capacity` is one shared integer (1–50). If they need separate pools (e.g., 10 PCs + 3 PS5s + 1 Sim Rig), we can add per-resource capacity pools.

### Q2. Squad / Multi-Seat Bookings ("Book 5 PCs Together")

**You:** "When a college squad books for 7 PM, do they book 1 slot under one name or do they need to reserve **5 PCs at once** so nobody else takes them?"

- **Tag:** `Buildable Add-On (v2/Custom)`
- **Tech Note:** Today 1 booking consumes 1 unit of `capacity` (though the pre-booking intake rule can ask *"How many players?"* and record it in `appointments.notes`). True multi-seat decrement (`seats_requested`) is a clean add-on if squads are a big pain point.

### Q3. Advance Deposit / UPI No-Show Protection

**You:** "Do you get fake bookings or no-shows on weekends? Would you want a small **₹50 or ₹100 UPI advance** to lock a slot, or do reminders work well enough?"

- **Tag:** `Buildable Add-On (v2/Custom)` *(Reminders are Already Built)*
- **Tech Note:** Day-before and 2-hour reminders are live today. Razorpay is integrated for vendor SaaS billing; per-booking customer UPI deposit is on the post-pilot roadmap.

### Q4. Night Passes & Cross-Midnight Timings

**You:** "Do you run **Night Packs** (like 11 PM to 7 AM) or peak/off-peak pricing (e.g., ₹60/hr mornings, ₹100/hr evenings)?"

- **Tag:** `Already Built (FAQ) + Buildable Add-On (Cross-Midnight Slots)`
- **Tech Note:** Peak/off-peak rates can go straight into the rate card FAQ today. Check if their working hours cross midnight—slot generation may need cross-midnight handling if they want online booking for 11 PM–7 AM.

### Q5. Game Library & Rig Specs FAQ

**You:** "What are the top 5 questions gamers ask before booking? Is it mostly **which games are installed** (Valorant, FC 25, GTA V) and **GPU / monitor Hz**?"

- **Tag:** `Already Built (Config Only)`
- **Tech Note:** Zero code needed—just paste their game list, GPU/RAM/Hz specs, and rules (e.g., *"own Steam/Riot account required"*) into `knowledge_chunks`.

### Q6. Snacks, Tournaments & Birthday/Group Packages

**You:** "Do you host weekend **LAN tournaments** (Valorant/FIFA) or **birthday/private group bookings**? How do you handle registrations right now?"

- **Tag:** `Already Built (Escalation) / Buildable Add-On (Tournament Form)`
- **Tech Note:** Today, group/party requests automatically escalate to the owner with customer details. Dedicated tournament registration + bracket updates would be a custom v2 add-on.

### Q7. Walk-In PC Timer Software (Gizmo, ggLeap, Smartlaunch, etc.)

**You:** "What software do you use on your counter PC to start/stop timers—**Gizmo, ggLeap, or manual/Excel**? Is tapping 'Add Walk-in' in our dashboard okay, or would you want it synced later?"

- **Tag:** `Buildable Add-On (v2/Custom)`
- **Tech Note:** Manual walk-in booking & time-blocking in `/dashboard` works out of the box. Ask what timer tool they use so you know if an API/webhook integration is ever worth building.

### Q8. Where Do 80% of Inquiries Come From?

**You:** "If you look at the last 20 inquiries you got, how many came from **WhatsApp, Instagram DMs, Google Maps calls/messages, or Discord**?"

- **Tag:** `Discovery Signal`
- **Tech Note:** Helps you prioritize Instagram DM / Discord / WhatsApp Channel order after Task 3.4 goes live.

### Q9. Counter Staff Access & Google Reviews

**You:** "Do you have a **counter manager / shift boy** who needs their own login to mark walk-ins, and do you actively push customers for **Google Reviews** after a session?"

- **Tag:** `Buildable Add-On (Post-Pilot)`
- **Tech Note:** Both staff/receptionist logins and automated post-visit Google review requests are already noted as post-pilot items in `TASKS.md`.

---

## 4. One-Page Meeting Capture Sheet

Fill this out during or immediately after the pitch so you can track pilot setup and prioritize what to build next.

```markdown
### Cafe Lead Capture
- **Cafe Name & Area:** 
- **Owner Name & Phone / Email:** 
- **Date of Pitch:** 

### Station & Pricing Breakdown
- **Total Stations:** ___ PCs (Standard: ___, VIP/RTX: ___), ___ PS5s, ___ Other (VR/Sim): ___
- **Operating Hours (incl. Night Pack?):** 
- **Rate Card Photo/PDF Collected?** [ ] Yes  [ ] No
- **PC Timer Software Used:** [ ] Gizmo  [ ] ggLeap  [ ] Manual/Excel  [ ] Other: ______

### Inquiry Channels (Rank 1–4)
- [ ] WhatsApp   [ ] Instagram DM   [ ] Google Maps / Calls   [ ] Walk-ins only

### Top Pain Points Mentioned
1. 
2. 
3. 

### Extra Requirements They Asked For (Check all that apply)
- [ ] Separate PC vs. PS5 vs. Sim capacity pools
- [ ] Multi-seat squad booking ("Book 5 PCs at once")
- [ ] Customer UPI advance deposit (no-show protection)
- [ ] Cross-midnight Night Pack booking slots
- [ ] Weekend tournament registration flow
- [ ] Counter staff login (separate from owner)
- [ ] Post-visit Google Review link
- [ ] Direct WhatsApp Cloud API auto-reply (Task 3.4)
- [ ] Other: _________________________________________________

### Outcome & Next Step
- **Pilot Agreed?** [ ] Yes (Draft Mode)  [ ] Needs follow-up  [ ] Not interested
- **Target Onboarding Date:** 
- **Booking Slug Created:** `/b/`
```
