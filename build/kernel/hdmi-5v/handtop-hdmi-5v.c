// SPDX-License-Identifier: GPL-2.0-only
/*
 * HDMI 5 V on battery for Allwinner H700 handhelds with an AXP717.
 *
 * An HDMI source has to feed 5 V into the cable; many displays don't report themselves without it.
 * On these handhelds it comes from the charger or from the power chip's booster, which the device
 * tree switches on only for USB host mode, so on battery those displays stay invisible.
 *
 * This asks for the same booster through the regulator framework, which counts its users. Leaving
 * it on costs too much battery, so it is on for 0.1 s every 3 s, and stays on once a display
 * answers. Drop our request on charger detection and before sleep or shutdown. The decisions are in
 * logic.h; docs/kernel.md has the reasons, the measurements and how to switch it off.
 */
#include <linux/atomic.h>
#include <linux/delay.h>
#include <linux/device.h>
#include <linux/err.h>
#include <linux/ktime.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/of_platform.h>
#include <linux/platform_device.h>
#include <linux/power_supply.h>
#include <linux/reboot.h>
#include <linux/regmap.h>
#include <linux/regulator/consumer.h>
#include <linux/suspend.h>
#include <linux/workqueue.h>
#include "logic.h"

#define PHY_STAT0	0x3004	/* the HDMI controller's status; read only */
#define PHY_HPD		0x02

static struct platform_device *pdev, *hdmi;
static struct regulator *boost;
static struct power_supply *charger, *battery;
static DEFINE_MUTEX(lock);
static struct hv_state state;
static bool held, broken, search;
static atomic_t power_events = ATOMIC_INIT(0);
static void work_fn(struct work_struct *work);
static DECLARE_DELAYED_WORK(work, work_fn);

/* Does nothing while the work is disabled (see block()). */
static void kick(void)
{
	mod_delayed_work(system_percpu_wq, &work, 0);
}

static bool enabled = true;
static int set_enabled(const char *val, const struct kernel_param *kp)
{
	int ret = param_set_bool(val, kp);

	if (!ret && pdev)
		kick();
	return ret;
}
static const struct kernel_param_ops enabled_ops = { .set = set_enabled, .get = param_get_bool };
module_param_cb(enabled, &enabled_ops, &enabled, 0644);
MODULE_PARM_DESC(enabled, "feed 5 V to HDMI while on battery");

/* A value that can't be read counts as the unsafe one. */
static int read_prop(struct power_supply *psy, enum power_supply_property prop, int unsafe)
{
	union power_supply_propval val;

	return power_supply_get_property(psy, prop, &val) ? unsafe : val.intval;
}

static int is_hdmi_audio(struct device *dev, const void *unused)
{
	return dev->bus == &platform_bus_type &&
	       !strcmp(to_platform_device(dev)->name, "dw-hdmi-i2s-audio");
}

/* On H700 dw_hdmi_probe registers the built-in I2S child after enabling
 * both clocks. dw_hdmi_remove must unbind it before releasing either
 * clock or the map, even if bridge attachment failed. The parent device
 * itself outlives the component and can't protect the read.
 */
static int plug_signal(void)
{
	struct device *audio = device_find_child(&hdmi->dev, NULL, is_hdmi_audio);
	struct regmap *map;
	unsigned int val;
	int plug = -ENODEV;

	if (!audio)
		return plug;
	if (device_trylock(audio)) {
		if (device_is_bound(audio)) {
			map = dev_get_regmap(&hdmi->dev, NULL);
			if (map && !regmap_read(map, PHY_STAT0, &val))
				plug = !!(val & PHY_HPD);
		}
		device_unlock(audio);
	}
	put_device(audio);
	return plug;
}

/* Called under lock. While we hold a vote, keep the module and its
 * regulator handle alive. Only USB can release USB's vote.
 */
static int release_boost(void)
{
	int ret, i;

	if (!held)
		return 0;
	for (i = 0; i < 3; i++) {
		if (i)
			msleep(HV_STEP);
		ret = regulator_disable(boost);
		if (!ret) {
			held = false;
			module_put(THIS_MODULE);
			return 0;
		}
	}
	dev_err_ratelimited(&pdev->dev, "could not switch the booster off: %d\n", ret);
	return ret;
}

static bool charging(void)
{
	return read_prop(charger, POWER_SUPPLY_PROP_ONLINE, 1);
}

static void request_boost(void)
{
	int ret;

	if (!try_module_get(THIS_MODULE))
		return;
	ret = regulator_enable(boost);
	if (ret) {
		module_put(THIS_MODULE);
		dev_err(&pdev->dev, "could not switch the booster on, giving up: %d\n", ret);
		broken = true;
	} else {
		held = true;
	}
}

static unsigned int step(void)
{
	struct hv_in in = {};
	unsigned int next = HV_CALM;
	bool was;

	mutex_lock(&lock);
	/* A failed release takes priority over the next pulse or search. */
	if (held && !state.on && release_boost())
		goto out;
	was = state.connected;
	in.now = ktime_get_ns() / NSEC_PER_MSEC;
	in.enabled = READ_ONCE(enabled) && !broken;
	in.events = atomic_xchg(&power_events, 0);
	in.charger = charging();
	in.search = xchg(&search, false);
	if (in.enabled && !in.charger) {
		in.battery = read_prop(battery, POWER_SUPPLY_PROP_CAPACITY, 0);
		if (in.battery > HV_LOW && (was || in.battery >= HV_LOW_LOOK))
			in.plug = plug_signal();
	}
	next = hv_step(&state, &in);
	if (state.on && !held) {
		/* A charger can arrive during the battery read or the enable itself. */
		in.charger = charging() || atomic_read(&power_events);
		if (!in.charger) {
			request_boost();
			in.enabled = held;
			in.charger = held && charging();
		}
	}
	if (atomic_read(&power_events))
		in.charger = 1;
	if (state.on && (in.charger || !in.enabled))
		next = hv_step(&state, &in);
	if (!state.on && release_boost())
		next = HV_CALM;
	if (state.connected != was)
		dev_info(&pdev->dev, "%s\n", state.connected ? "display found, keeping the 5 V on" : state.why);
out:
	mutex_unlock(&lock);
	return next;
}

static void work_fn(struct work_struct *w)
{
	queue_delayed_work(system_percpu_wq, &work, msecs_to_jiffies(step()));
}

/* A plugged-in charger is reported here at once; the regular checks are only the safety net. */
static int on_power(struct notifier_block *nb, unsigned long event, void *data)
{
	if (data == charger) {
		atomic_inc(&power_events);	/* survive disabled work and coalesced kicks */
		kick();
	}
	return NOTIFY_OK;
}
static struct notifier_block power_nb = { .notifier_call = on_power };

/* Leave notifications pending for wake. No detection I/O on the way down. */
static int block(void)
{
	const struct hv_in in = { .blocked = 1 };
	int ret;

	disable_delayed_work_sync(&work);
	mutex_lock(&lock);
	hv_step(&state, &in);
	ret = release_boost();
	mutex_unlock(&lock);
	return ret;
}

static void unblock(unsigned int delay)
{
	enable_delayed_work(&work);
	mod_delayed_work(system_percpu_wq, &work, msecs_to_jiffies(delay));
}

static int on_pm(struct notifier_block *nb, unsigned long event, void *data)
{
	switch (event) {
	case PM_SUSPEND_PREPARE:
		if (block()) {
			/* A vetoing notifier doesn't get PM_POST_SUSPEND. */
			unblock(HV_CALM);
			return notifier_from_errno(-EBUSY);
		}
		break;
	case PM_POST_SUSPEND:
		unblock(HV_CALM);	/* the HDMI driver first */
		break;
	}
	return NOTIFY_OK;
}
static struct notifier_block pm_nb = { .notifier_call = on_pm };

static int on_reboot(struct notifier_block *nb, unsigned long event, void *data)
{
	if (block())
		dev_crit(&pdev->dev, "booster release failed at shutdown\n");
	return NOTIFY_OK;
}
static struct notifier_block reboot_nb = { .notifier_call = on_reboot };

/* Writing anything looks for a display for a minute (the Display app; group video, udev rule). */
static ssize_t search_store(struct device *dev, struct device_attribute *attr, const char *buf, size_t n)
{
	WRITE_ONCE(search, true);
	kick();
	return n;
}
static DEVICE_ATTR_WO(search);

static ssize_t state_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	int n;

	mutex_lock(&lock);
	n = sysfs_emit(buf, "%s: %s\n", held ? "on" : "off", state.why);
	mutex_unlock(&lock);
	return n;
}
static DEVICE_ATTR_RO(state);

static struct attribute *hv_attrs[] = { &dev_attr_search.attr, &dev_attr_state.attr, NULL };
ATTRIBUTE_GROUPS(hv);

static int __init hdmi_5v_init(void)
{
	struct device_node *node;
	int ret;

	if (!of_machine_is_compatible("allwinner,sun50i-h700"))
		return -ENODEV;
	node = of_find_compatible_node(NULL, NULL, "allwinner,sun50i-h616-dw-hdmi");
	hdmi = node ? of_find_device_by_node(node) : NULL;
	of_node_put(node);
	if (!hdmi)
		return -ENODEV;
	hv_start(&state);
	disable_delayed_work(&work);	/* until unblock() */

	ret = -ENOMEM;
	pdev = platform_device_alloc("handtop-hdmi-5v", PLATFORM_DEVID_NONE);
	if (!pdev)
		goto err_hdmi;
	ret = -ENODEV;
	charger = power_supply_get_by_name("axp20x-usb");
	battery = power_supply_get_by_name("battery");
	if (!charger || !battery)
		goto err_psy;
	pdev->dev.groups = hv_groups;
	ret = platform_device_add(pdev);
	if (ret)
		goto err_psy;
	boost = regulator_get_optional(&pdev->dev, "boost");
	if (IS_ERR(boost)) {
		ret = PTR_ERR(boost);
		goto err_dev;
	}
	ret = power_supply_reg_notifier(&power_nb);
	if (ret)
		goto err_boost;
	ret = register_pm_notifier(&pm_nb);
	if (ret)
		goto err_power;
	ret = register_reboot_notifier(&reboot_nb);
	if (ret)
		goto err_pm;
	unblock(0);
	return 0;

err_pm:
	unregister_pm_notifier(&pm_nb);
err_power:
	power_supply_unreg_notifier(&power_nb);
err_boost:
	regulator_put(boost);
err_dev:
	platform_device_del(pdev);
err_psy:
	if (battery)
		power_supply_put(battery);
	if (charger)
		power_supply_put(charger);
	platform_device_put(pdev);
err_hdmi:
	put_device(&hdmi->dev);
	return ret;
}
module_init(hdmi_5v_init);

static void __exit hdmi_5v_exit(void)
{
	unregister_reboot_notifier(&reboot_nb);
	unregister_pm_notifier(&pm_nb);
	power_supply_unreg_notifier(&power_nb);
	block();
	regulator_put(boost);
	power_supply_put(battery);
	power_supply_put(charger);
	platform_device_unregister(pdev);
	put_device(&hdmi->dev);
}
module_exit(hdmi_5v_exit);

MODULE_DESCRIPTION("HDMI 5 V on battery for H700 handhelds");
MODULE_LICENSE("GPL");
