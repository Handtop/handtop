/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * When the HDMI 5 V is on. No hardware here: the module (handtop-hdmi-5v.c) reads the charger, the
 * battery and the plug signal, calls hv_step() and does what it says. tests/test_hdmi_5v.py runs
 * the same code on a PC. All times are in milliseconds of a clock that only goes forward.
 */
#ifndef HANDTOP_HDMI_5V_LOGIC_H
#define HANDTOP_HDMI_5V_LOGIC_H

#define HV_SETTLE	3000	/* a charger comes and goes for up to 1.5 s while it connects */
#define HV_LOOK_EVERY	3000	/* a short look for a display, this often */
#define HV_LOOK		100	/* a TV answers about 30 ms after the 5 V comes on */
#define HV_LONG_EVERY	30000	/* and a long one, for slow displays and adapters */
#define HV_LONG		1000
#define HV_SEARCH	60000	/* 5 V on without a break: start, waking up, charger out, Display app */
#define HV_GONE		3000	/* a TV waking up drops out for a moment */
#define HV_STEP		20	/* between checks during a look */
#define HV_CALM		1000	/* between checks otherwise */
#define HV_LOW_LOOK	15	/* battery %: no looking below this */
#define HV_LOW		5	/* and nothing at all below this; Handtop shuts down here */

struct hv_in {
	unsigned long long now;
	int enabled;		/* the module's switch */
	int blocked;		/* sleep, shutdown or unload */
	int charger;		/* a charger is connected, or that can't be read */
	int battery;		/* %, 0 when it can't be read */
	int plug;		/* the display's plug signal, negative if the driver isn't ready */
	int search;		/* someone asked to look now (Display app) */
	int events;		/* charger notifications since the last sample */
};

struct hv_state {
	int on;			/* the answer: 5 V on or off */
	int connected;
	int stopped;		/* the rules forbade it at the last look */
	int charging;
	unsigned long long charger_came, search_end, look_end, next_look, next_long, gone_since;
	unsigned long long charger_left;
	const char *why;
};

static inline void hv_start(struct hv_state *s)
{
	*s = (struct hv_state){ .stopped = 1, .why = "starting" };
}

static inline const char *hv_forbidden(struct hv_state *s, const struct hv_in *in)
{
	if (in->blocked) {
		s->charging = 0;	/* no reliable history across sleep */
		s->charger_left = 0;
		return "sleep, shutdown or unload";
	}
	/* A short insertion can already be over when we sample. After a known
	 * removal the AXP717 also reports the same low level again about 50 ms
	 * later. Don't interrupt a TV for that one echo.
	 */
	if (in->charger && !s->charging)
		s->charger_came = in->now;
	if (!in->charger && s->charging)
		s->charger_left = in->now;
	else if (!in->charger && in->events) {
		if (in->events > 1 || !s->charger_left || in->now - s->charger_left > 200)
			s->charger_came = in->now;
		s->charger_left = 0;
	}
	s->charging = in->charger;
	if (!in->enabled)
		return "switched off";
	if (in->charger)
		return "charger connected";
	if (s->charger_came && in->now < s->charger_came + HV_SETTLE)
		return "charger settling";
	if (in->battery <= HV_LOW || (!s->connected && in->battery < HV_LOW_LOOK))
		return "battery low";
	if (in->plug < 0)
		return "HDMI not ready";
	return 0;
}

/* Sets s->on; returns when to call again. A changed charger, sleep or switch calls at once. */
static inline unsigned int hv_step(struct hv_state *s, const struct hv_in *in)
{
	const char *no = hv_forbidden(s, in);
	unsigned long long now = in->now;

	if (no) {
		s->on = s->connected = 0;
		s->stopped = 1;
		s->why = no;
		return HV_CALM;
	}
	if (s->stopped || in->search) {
		s->search_end = now + HV_SEARCH;
		if (s->stopped)
			s->next_long = now + HV_SEARCH;
		s->stopped = 0;
	}

	if (in->plug) {
		s->on = s->connected = 1;
		s->gone_since = 0;
		s->why = "display connected";
		return HV_CALM;
	}
	if (s->connected) {
		if (!s->gone_since)
			s->gone_since = now;
		if (now < s->gone_since + HV_GONE)
			return HV_CALM;
		s->connected = 0;
		s->gone_since = 0;
		s->on = 0;
		s->next_look = now + HV_LOOK_EVERY;
	}

	s->why = "looking for a display";
	if (now < s->search_end) {
		s->on = 1;
		s->look_end = s->search_end;
		return 5 * HV_STEP;
	}
	if (s->on && now >= s->look_end) {
		s->on = 0;
		if (s->next_look <= now)
			s->next_look = now + HV_LOOK_EVERY;
	} else if (!s->on && now >= s->next_look) {
		s->on = 1;
		s->look_end = now + HV_LOOK;
		s->next_look = now + HV_LOOK_EVERY;
		if (now >= s->next_long) {
			s->look_end = now + HV_LONG;
			s->next_long = now + HV_LONG_EVERY;
		}
	}
	if (s->on)
		return HV_STEP;
	return s->next_look > now ? s->next_look - now : 1;
}

#endif
