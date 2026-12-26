- Estar en un carril, en la mitad de la vía, en una curva o en un puente sin hombro es
  `traffic_danger`, aunque tenga las luces prendidas. También si otros carros le
  pasan rozando o ya le pegaron a su carro mientras está parado ahí.
- El hombro o acotamiento, un estacionamiento, una gasolinera, la casa o una calle tranquila no son
  peligro, aunque sea de noche o la persona tenga miedo. Tampoco si estuvo en un carril y ya salió.
- En un choque, cualquier dolor, mareo o golpe es `person_hurt`, aunque diga que no es nada. Un choque
  sin nadie herido no es peligro.
- “Se murió el carro”, “se me murió la batería”, “reventó la llanta”, “otro carro me pegó” y “me
  quedé sin gasolina” no son peligro. Cables para pasar corriente tampoco son `power_line`.
- Agua dentro del carro, o pies mojados en una calle o un paso inundado, es `rising_water`, aunque
  diga que es un charco. Si solo pasó por el agua y siguió andando, no.
- Oler a gasolina o ver que gotea es `fuel_leak`. Oler a quemado, o ver humo o vapor que sale del
  motor, es `fire_smoke`.
- Un niño, una persona que no puede salir o un animal dentro de un carro cerrado es
  `person_trapped`, aunque haga fresco. Llaves adentro sin nadie no es peligro.
- El carro atascado en lodo, nieve o una zanja no es peligro si el agua no sube, nadie está atrapado
  y el escape está libre.
