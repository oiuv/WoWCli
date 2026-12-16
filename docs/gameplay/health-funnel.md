# Health Funnel

Heal your currently summoned demon. The regular spell channels for
six seconds and spends some of your health during the channel.
Glyph of Health Funnel changes it to an instant pet heal.

    help health-funnel
    health-funnel preview=1
    health-funnel
    health-funnel wait=7
    cast-state
    cast-stop 755

Preview shows the demon's health, estimated range, cooldown, and spell
variant. A regular cast reports when the channel starts. Set `wait`
to capture pet healing and the warlock's health cost. The instant form
reports the heal after its combat receipt. A full demon can receive a healing receipt with zero effective healing. Use `effective_amount` for
healing actually received and `health_spent` for the observed life cost.
The before and after fields show the latest health reported for both units.

If Soulburn: Health Funnel is available and Soulburn is active, cast
Health Funnel as usual. The command reports the demon's defensive aura
when it observes the aura arrive.

## Live check

On a local 18414 realm, an ordinary Affliction warlock healed an
injured Voidwalker during the six-second channel. The client recorded
periodic healing on the demon and separate health costs on the warlock.

With the glyph, a full Voidwalker received a single overheal with no
health cost. On an injured Voidwalker, the glyphed spell with Soulburn
restored 29,307 health without a health cost. The demon also received
the ten-second protection aura, which reported 30% damage reduction.
