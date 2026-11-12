// Copyright (c) 2024 Computer Vision Center (CVC) at the Universitat Autonoma
// de Barcelona (UAB).
//
// This work is licensed under the terms of the MIT license.
// For a copy, see <https://opensource.org/licenses/MIT>.

#pragma once

#include "Carla/Weather/Weather.h"

#include "WeigongcunWeather.generated.h"

class UDirectionalLightComponent;
class UExponentialHeightFogComponent;
class USkyAtmosphereComponent;
class USkyLightComponent;
class UParticleSystemComponent;
class UMaterialParameterCollection;
class UMaterialInterface;
class UStaticMeshComponent;

/// Lightweight weather actor for custom maps that do not ship a CARLA weather
/// blueprint. It reads AWeather::GetCurrentWeather() every tick, so
/// world.set_weather() from the Python client is reflected in the level.
UCLASS()
class CARLA_API AWeigongcunWeather : public AWeather
{
  GENERATED_BODY()

public:
  AWeigongcunWeather(const FObjectInitializer &ObjectInitializer);

  virtual void BeginPlay() override;
  virtual void Tick(float DeltaSeconds) override;

private:
  void CacheLightComponents();
  void ApplyCurrentWeather();
  void UpdateRain();
  void SetRoadWetness(float Wetness);
  void RestoreRoadMaterials();

  UPROPERTY()
  UDirectionalLightComponent *SunLight = nullptr;

  UPROPERTY()
  UDirectionalLightComponent *MoonLight = nullptr;

  UPROPERTY()
  USkyLightComponent *SkyLight = nullptr;

  UPROPERTY()
  UExponentialHeightFogComponent *HeightFog = nullptr;

  UPROPERTY()
  USkyAtmosphereComponent *SkyAtmosphere = nullptr;

  UPROPERTY()
  UParticleSystemComponent *RainParticles = nullptr;

  UPROPERTY()
  UMaterialParameterCollection *WeatherParameters = nullptr;

  UPROPERTY()
  UMaterialInterface *WetRoadMaterial = nullptr;

  struct FRoadMaterialOverride
  {
    TWeakObjectPtr<UStaticMeshComponent> Component;
    int32 MaterialIndex = 0;
    TWeakObjectPtr<UMaterialInterface> OriginalMaterial;
  };

  TArray<FRoadMaterialOverride> RoadMaterialOverrides;
  bool bRoadMaterialsWet = false;

  FWeatherParameters LastAppliedWeather;
  bool bHasAppliedWeather = false;
  float LastRainNotifyTime = -100.0f;
};